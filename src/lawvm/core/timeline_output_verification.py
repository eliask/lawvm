"""Independent verification of detached timeline-output products.

The verifier reads only the finished product's immutable primitive bytes and
root inventory.  It does not call the workspace, planner, executor,
finalization, producer constructors, producer equality, or producer semantic
projectors.  Its JSON codec and SHA-256 calculation are separate stdlib
bindings in this module so mutation of a function object captured by the
producer cannot mutate the verifier's implementation.

The verifier reports agreement or one typed disagreement.  It has no mutable
product reference after boundary extraction and cannot repair a product,
select an event, authorize execution, or mutate a serving map.
"""

from dataclasses import dataclass
from enum import StrEnum
from hashlib import sha256 as _checker_sha256
import json as _checker_json
from typing import Mapping, Never, Protocol, Sequence, TypeIs, final


TIMELINE_FROZEN_OUTPUT_VERIFIER_ID = (
    "core.timeline.frozen_output_primitive_verifier.v1"
)
TIMELINE_FROZEN_OUTPUT_VERIFIER_BOUNDARY = (
    "frozen_product.canonical_primitives_and_root_inventory.v1"
)

_VALUE_MAP_SCHEMA = "timeline.value_map_root.internal.v1"
_VALUE_MAP_PROFILE = (
    "timeline.value_map.canonical_address_final_version_commitments.v1"
)
_OCCURRENCE_MAPPING_SCHEMA = "timeline.occurrence_mapping_root.internal.v1"
_OCCURRENCE_MAPPING_PROFILE = (
    "timeline.occurrence_mapping.coordinate_output_commitment.v1"
)
_OUTPUT_ACCOUNT_SCHEMA = "timeline.output_account_root.internal.v3"
_OUTPUT_ACCOUNT_PROFILE = (
    "timeline.output_account.complete_declared_output_account.v3"
)
_SERVING_SCHEMA = "timeline.frozen_serving_value_map.internal.v1"
_DECLARED_SCHEMA = "timeline.frozen_declared_producer_population.internal.v1"
_PRODUCED_SCHEMA = "timeline.frozen_produced_output_ledger.internal.v1"
_TRANSFORMATION_SCHEMA = "timeline.frozen_transformation_population.internal.v1"
_WRITER_RECEIPT_SCHEMA = (
    "timeline.frozen_writer_coordinate_receipt_population.internal.v2"
)
_RECONCILIATION_SCHEMA = (
    "timeline.frozen_reconciliation_receipt_population.internal.v1"
)
_STANDALONE_TERMINAL_SCHEMA = (
    "timeline.frozen_standalone_event_terminal_population.internal.v3"
)
_RESIDUAL_SCHEMA = "timeline.frozen_output_residual_population.internal.v3"
_COVERAGE_SCHEMA = "timeline.frozen_output_account_coverage.internal.v1"
_INTRINSIC_VERSION_SCHEMA = "timeline.intrinsic_final_version.internal.v1"

_BASE_PRODUCER_SCHEMA = "timeline.base_version_producer.internal.v3"
_OPERATION_PRODUCER_SCHEMA = "timeline.operation_version_producer.internal.v3"
_EVENT_PRODUCER_SCHEMA = "timeline.temporal_event_version_producer.internal.v3"
_MIGRATION_PRODUCER_SCHEMA = "timeline.migration_version_producer.internal.v1"
_CONTRIBUTION_PRODUCER_SCHEMA = (
    "timeline.committed_contribution_version_producer.internal.v1"
)
_DECLARED_POPULATION_ROOT_SCHEMA = (
    "timeline.declared_producer_population.internal.v3"
)
_OUTPUT_SUBJECT_SCHEMA = "timeline.produced_version_output_subject.internal.v3"
_OUTPUT_KEY_SCHEMA = "timeline.output_key.internal.v2"
_ROW_IDENTITY_SCHEMA = "timeline.produced_version_row_identity.internal.v4"
_PRODUCED_POPULATION_SCHEMA = "timeline.produced_version_population.internal.v3"
_PRODUCTION_JOIN_SCHEMA = "timeline.version_production_join.internal.v3"
_ENRICHMENT_JOIN_SCHEMA = "timeline.version_enrichment_join.internal.v3"
_FINAL_MAP_OCCURRENCE_SCHEMA = "timeline.final_output_occurrence.internal.v2"
_RECONCILIATION_RECEIPT_SCHEMA = (
    "timeline.version_reconciliation_receipt.internal.v3"
)

_PARTITIONS = (
    "base",
    "operation",
    "temporal_event",
    "migration",
    "committed_contribution",
)
_WRITABLE_PARTITIONS = ("base", "operation", "temporal_event")
_ROOT_HEX = frozenset("0123456789abcdef")

type Primitive = (
    None
    | bool
    | int
    | str
    | Sequence[Primitive]
    | Mapping[str, Primitive]
)


class _TimelineOutputRootDomainPrimitiveSource(Protocol):
    @property
    def value(self) -> str: ...


class TimelineOutputRootInventoryEntryPrimitiveSource(Protocol):
    @property
    def domain(self) -> _TimelineOutputRootDomainPrimitiveSource: ...

    @property
    def schema(self) -> str: ...

    @property
    def profile(self) -> str: ...

    @property
    def canonical_preimage(self) -> bytes: ...

    @property
    def baseline_root(self) -> str: ...


class TimelineOutputRootInventoryPrimitiveSource(Protocol):
    @property
    def value_map(self) -> TimelineOutputRootInventoryEntryPrimitiveSource: ...

    @property
    def occurrence_mapping(
        self,
    ) -> TimelineOutputRootInventoryEntryPrimitiveSource: ...

    @property
    def output_account(self) -> TimelineOutputRootInventoryEntryPrimitiveSource: ...


class TimelineFrozenOutputAccountPrimitiveSource(Protocol):
    @property
    def declared_population(self) -> bytes: ...

    @property
    def production_joins(self) -> bytes: ...

    @property
    def produced_outputs(self) -> bytes: ...

    @property
    def transformations(self) -> bytes: ...

    @property
    def writer_coordinate_receipts(self) -> bytes: ...

    @property
    def reconciliation_receipts(self) -> bytes: ...

    @property
    def standalone_event_terminals(self) -> bytes: ...

    @property
    def residual_commitments(self) -> bytes: ...

    @property
    def coverage(self) -> bytes: ...

    @property
    def canonical_preimage(self) -> bytes: ...


class TimelineFrozenOutputProductPrimitiveSource(Protocol):
    @property
    def serving_value_map_projection(self) -> bytes: ...

    @property
    def placement_relation_projection(self) -> bytes: ...

    @property
    def output_account(self) -> TimelineFrozenOutputAccountPrimitiveSource: ...

    @property
    def root_inventory(self) -> TimelineOutputRootInventoryPrimitiveSource: ...


def _is_exact_list(value: Primitive) -> TypeIs[list[Primitive]]:
    return type(value) is list


def _is_exact_mapping(value: Primitive) -> TypeIs[dict[str, Primitive]]:
    return type(value) is dict


class TimelineOutputVerificationDisagreementCode(StrEnum):
    """Closed failure families emitted by independent output verification."""

    PRIMITIVE_SPECIES = "primitive_species"
    CANONICAL_ENCODING = "canonical_encoding"
    SCHEMA_PROFILE = "schema_profile"
    ROOT_MISMATCH = "root_mismatch"
    FROZEN_SECTION = "frozen_section"
    DECLARED_POPULATION = "declared_population"
    PRODUCER_TERMINAL = "producer_terminal"
    OUTPUT_SUBJECT = "output_subject"
    OUTPUT_KEY = "output_key"
    PRODUCTION_JOIN = "production_join"
    TRANSFORMATION = "transformation"
    TERMINAL_DISPOSITION = "terminal_disposition"
    PLACEMENT = "placement"
    RECONCILIATION = "reconciliation"
    RESIDUAL_ACCOUNTING = "residual_accounting"
    COVERAGE = "coverage"


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOutputVerificationDisagreement:
    """One typed reason a frozen product did not independently reconstruct."""

    code: TimelineOutputVerificationDisagreementCode
    path: str
    detail: str
    verifier_id: str = TIMELINE_FROZEN_OUTPUT_VERIFIER_ID


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TimelineOutputVerificationAgreement:
    """Independently reconstructed roots and complete-account cardinalities."""

    verifier_id: str
    boundary: str
    value_map_root: str
    occurrence_mapping_root: str
    output_account_root: str
    declared_partition_counts: tuple[int, int, int, int, int]
    producer_terminal_count: int
    zero_output_producer_terminal_count: int
    produced_occurrence_count: int
    final_placement_count: int
    transformation_count: int
    residual_finding_count: int


type TimelineOutputVerificationResult = (
    TimelineOutputVerificationAgreement | TimelineOutputVerificationDisagreement
)


@final
class _VerificationFailure(ValueError):
    def __init__(
        self,
        *,
        code: TimelineOutputVerificationDisagreementCode,
        path: str,
        detail: str,
    ) -> None:
        self.code = code
        self.path = path
        self.detail = detail
        super().__init__(f"{code.value}:{path}:{detail}")


@final
class _VerifierInvariantError(RuntimeError):
    """Raised when a checked verifier fact violates its internal shape."""


def _fail(
    code: TimelineOutputVerificationDisagreementCode,
    path: str,
    detail: str,
) -> Never:
    raise _VerificationFailure(code=code, path=path, detail=detail)


def _reject_float(_value: str) -> Never:
    _fail(
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        "canonical_json",
        "floating-point values are not canonical primitives",
    )


def _reject_constant(_value: str) -> Never:
    _fail(
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
        "canonical_json",
        "non-finite numeric constants are not canonical primitives",
    )


def _pairs_to_mapping(
    pairs: list[tuple[str, Primitive]],
) -> dict[str, Primitive]:
    result: dict[str, Primitive] = {}
    for key, value in pairs:
        if type(key) is not str:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                "canonical_json.<key>",
                "mapping keys must be exact strings",
            )
        if key in result:
            _fail(
                TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
                f"canonical_json.{key}",
                "duplicate mapping key",
            )
        result[key] = value
    return result


def _require_exact_primitive(value: Primitive, *, path: str) -> None:
    pending: list[tuple[Primitive, str]] = [(value, path)]
    while pending:
        candidate, candidate_path = pending.pop()
        candidate_type = type(candidate)
        if candidate is None or candidate_type in {str, int, bool}:
            continue
        if _is_exact_list(candidate):
            candidate_list = candidate
            pending.extend(
                (nested, f"{candidate_path}[{index}]")
                for index, nested in reversed(tuple(enumerate(candidate_list)))
            )
            continue
        if _is_exact_mapping(candidate):
            candidate_mapping = candidate
            for key, nested in candidate_mapping.items():
                if type(key) is not str:
                    _fail(
                        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                        f"{candidate_path}.<key>",
                        "mapping keys must be exact strings",
                    )
                pending.append((nested, f"{candidate_path}.{key}"))
            continue
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            candidate_path,
            "value is not an exact immutable JSON primitive species",
        )


def _canonical_bytes(value: Primitive) -> bytes:
    _require_exact_primitive(value, path="canonical_json")
    return _checker_json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _identity_hash(value: Primitive) -> str:
    return "sha256:" + _checker_sha256(_canonical_bytes(value)).hexdigest()


def _decode(preimage: bytes, *, path: str) -> Primitive:
    if type(preimage) is not bytes:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
            path,
            "canonical preimage must be exact bytes",
        )
    try:
        text = preimage.decode("utf-8")
    except UnicodeDecodeError as exc:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            f"preimage is not UTF-8: {exc}",
        )
    try:
        decoded: Primitive = _checker_json.loads(
            text,
            object_pairs_hook=_pairs_to_mapping,
            parse_float=_reject_float,
            parse_constant=_reject_constant,
        )
    except _checker_json.JSONDecodeError as exc:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            f"preimage is not JSON: {exc.msg}",
        )
    _require_exact_primitive(decoded, path=path)
    if _canonical_bytes(decoded) != preimage:
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            "preimage is not the canonical byte encoding",
        )
    return decoded


def _mapping(
    value: Primitive,
    *,
    path: str,
    fields: frozenset[str] | None = None,
    code: TimelineOutputVerificationDisagreementCode = (
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES
    ),
) -> dict[str, Primitive]:
    if not _is_exact_mapping(value):
        _fail(code, path, "value must be an exact mapping")
    result = value
    if fields is not None and frozenset(result) != fields:
        _fail(code, path, "mapping fields do not match the closed schema")
    return result


def _list(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES
    ),
) -> list[Primitive]:
    if not _is_exact_list(value):
        _fail(code, path, "value must be an exact list")
    result = value
    return result


def _text(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES
    ),
) -> str:
    if type(value) is not str:
        _fail(code, path, "value must be an exact string")
    result: str = value
    return result


def _integer(
    value: Primitive,
    *,
    path: str,
    minimum: int = 0,
    code: TimelineOutputVerificationDisagreementCode = (
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES
    ),
) -> int:
    if type(value) is not int or value < minimum:
        _fail(code, path, f"value must be an exact integer >= {minimum}")
    result: int = value
    return result


def _optional_integer(
    value: Primitive,
    *,
    path: str,
    minimum: int = 0,
    code: TimelineOutputVerificationDisagreementCode = (
        TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES
    ),
) -> int | None:
    if value is None:
        return None
    return _integer(value, path=path, minimum=minimum, code=code)


def _root(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH
    ),
) -> str:
    root = _text(value, path=path, code=code)
    if (
        len(root) != 71
        or not root.startswith("sha256:")
        or any(character not in _ROOT_HEX for character in root[7:])
    ):
        _fail(code, path, "value must be one lowercase sha256 root")
    return root


def _optional_root(
    value: Primitive,
    *,
    path: str,
    code: TimelineOutputVerificationDisagreementCode = (
        TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH
    ),
) -> str | None:
    if value is None:
        return None
    return _root(value, path=path, code=code)


def _content_digest(value: Primitive, *, path: str) -> str:
    digest = _text(value, path=path)
    if len(digest) != 64 or any(character not in _ROOT_HEX for character in digest):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            path,
            "content root must be one lowercase SHA-256 digest",
        )
    return digest


def _require_sorted(rows: list[Primitive], *, path: str) -> None:
    if rows != sorted(rows, key=_canonical_bytes):
        _fail(
            TimelineOutputVerificationDisagreementCode.CANONICAL_ENCODING,
            path,
            "relation rows must use canonical byte order",
        )


def _address(value: Primitive, *, path: str) -> dict[str, Primitive]:
    row = _mapping(
        value,
        path=path,
        fields=frozenset({"path", "special", "ordinals", "root"}),
    )
    address_path = _list(row["path"], path=f"{path}.path")
    for index, part_value in enumerate(address_path):
        part = _list(part_value, path=f"{path}.path[{index}]")
        if len(part) != 2:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.path[{index}]",
                "address path item must be an exact pair",
            )
        kind_value, label_value = part
        _text(kind_value, path=f"{path}.path[{index}].kind")
        _text(label_value, path=f"{path}.path[{index}].label")
    special = row["special"]
    if special is not None:
        _text(special, path=f"{path}.special")
    ordinals = _list(row["ordinals"], path=f"{path}.ordinals")
    for index, ordinal_value in enumerate(ordinals):
        ordinal = _list(ordinal_value, path=f"{path}.ordinals[{index}]")
        if len(ordinal) != 2:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.ordinals[{index}]",
                "ordinal must be an exact pair",
            )
        path_index_value, ordinal_number_value = ordinal
        _integer(path_index_value, path=f"{path}.ordinals[{index}].path_index")
        _integer(ordinal_number_value, path=f"{path}.ordinals[{index}].ordinal")
    root_value = row["root"]
    if root_value is not None:
        _text(root_value, path=f"{path}.root")
    return row


def _intrinsic_version(value: Primitive, *, path: str) -> dict[str, Primitive]:
    row = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "schema",
                "effective",
                "enacted",
                "expires",
                "variant_kind",
                "applicability",
                "content_root",
                "source",
                "snapshot_ownership",
                "replay_origin",
            }
        ),
    )
    if row["schema"] != _INTRINSIC_VERSION_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            f"{path}.schema",
            "intrinsic version schema is incorrect",
        )
    for name in (
        "effective",
        "enacted",
        "expires",
        "variant_kind",
        "snapshot_ownership",
    ):
        _text(row[name], path=f"{path}.{name}")
    _content_digest(row["content_root"], path=f"{path}.content_root")
    applicability = _list(row["applicability"], path=f"{path}.applicability")
    for index, predicate_value in enumerate(applicability):
        predicate = _list(
            predicate_value,
            path=f"{path}.applicability[{index}]",
        )
        if len(predicate) != 2:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                f"{path}.applicability[{index}]",
                "applicability row must be an exact pair",
            )
        dimension_value, includes_value = predicate
        _text(dimension_value, path=f"{path}.applicability[{index}].dimension")
        includes = _list(
            includes_value,
            path=f"{path}.applicability[{index}].includes",
        )
        for include_index, include in enumerate(includes):
            _text(
                include,
                path=f"{path}.applicability[{index}].includes[{include_index}]",
            )
    source = row["source"]
    if source is not None:
        _mapping(source, path=f"{path}.source")
    _mapping(row["replay_origin"], path=f"{path}.replay_origin")
    return row


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ProducerFact:
    variant: str
    producer_root: str
    input_occurrence_root: str | None
    terminal_receipt_root: str | None
    occurrence_coordinate: int | None
    seed_kind: str | None
    primary_fact_root: str
    secondary_fact_root: str | None
    tertiary_fact_root: str | None


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ProducedFact:
    producer_root: str
    output_role: str
    output_subject_root: str
    output_occurrence_id: str
    address_preimage: bytes
    initial_version_commitment: str
    final_version_commitment: str
    enrichment_chain_root: str | None
    row_identity: str
    row_root: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _PlacementFact:
    address_preimage: bytes
    coordinate: int
    output_occurrence_id: str
    final_version_commitment: str


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _TransformationFact:
    variant: str
    address_preimage: bytes
    predecessor_output_occurrence_id: str | None
    predecessor_version_commitment: str | None
    successor_output_occurrence_id: str | None
    successor_version_commitment: str | None
    additional_outputs: tuple[tuple[str, str], ...]


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ProductionJoinVerification:
    producer_terminal_count: int
    zero_output_producer_terminal_count: int


def _input_occurrence(
    value: Primitive,
    *,
    path: str,
    expected_kind: str,
) -> tuple[str, int]:
    row = _mapping(
        value,
        path=path,
        fields=frozenset(
            {
                "input_account_root",
                "population_kind",
                "occurrence_coordinate",
                "replay_authorized",
            }
        ),
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    input_root = _root(
        row["input_account_root"],
        path=f"{path}.input_account_root",
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    if row["population_kind"] != expected_kind:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            f"{path}.population_kind",
            "input occurrence population kind is incorrect",
        )
    coordinate = _integer(
        row["occurrence_coordinate"],
        path=f"{path}.occurrence_coordinate",
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    if type(row["replay_authorized"]) is not bool or row["replay_authorized"]:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            f"{path}.replay_authorized",
            "input occurrence replay authorization must be exact false",
        )
    return input_root, coordinate


def _producer_fact(
    value: Primitive,
    *,
    partition: str,
    path: str,
) -> _ProducerFact:
    row = _mapping(
        value,
        path=path,
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    if "variant" not in row or row["variant"] != partition:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            f"{path}.variant",
            "producer variant does not match its declared partition",
        )
    producer_root = _root(
        row["producer_root"] if "producer_root" in row else None,
        path=f"{path}.producer_root",
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    input_root: str | None = None
    coordinate: int | None = None
    terminal_root: str | None = None
    seed_kind: str | None = None
    secondary: str | None = None
    tertiary: str | None = None
    if partition == "base":
        expected_fields = frozenset(
            {
                "variant",
                "producer_root",
                "input_occurrence",
                "base_occurrence_root",
                "terminal_receipt_root",
                "seed_kind",
            }
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "base producer fields are not exact",
            )
        input_root, coordinate = _input_occurrence(
            row["input_occurrence"],
            path=f"{path}.input_occurrence",
            expected_kind="operation_row",
        )
        primary = _root(
            row["base_occurrence_root"],
            path=f"{path}.base_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        terminal_root = _root(
            row["terminal_receipt_root"],
            path=f"{path}.terminal_receipt_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        seed_kind = _text(
            row["seed_kind"],
            path=f"{path}.seed_kind",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        if seed_kind not in {"structural", "title_or_facet"}:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                f"{path}.seed_kind",
                "base producer seed kind is not closed",
            )
        expected_root = _identity_hash(
            {
                "schema": _BASE_PRODUCER_SCHEMA,
                "base_occurrence_root": primary,
                "terminal_receipt_root": terminal_root,
                "seed_kind": seed_kind,
            }
        )
    elif partition == "operation":
        expected_fields = frozenset(
            {
                "variant",
                "producer_root",
                "input_occurrence",
                "operation_occurrence_root",
                "execution_terminal_receipt_root",
                "candidate_occurrence_root",
            }
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "operation producer fields are not exact",
            )
        input_root, coordinate = _input_occurrence(
            row["input_occurrence"],
            path=f"{path}.input_occurrence",
            expected_kind="operation_row",
        )
        primary = _root(
            row["operation_occurrence_root"],
            path=f"{path}.operation_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        terminal_root = _root(
            row["execution_terminal_receipt_root"],
            path=f"{path}.execution_terminal_receipt_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        secondary = _root(
            row["candidate_occurrence_root"],
            path=f"{path}.candidate_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        expected_root = _identity_hash(
            {
                "schema": _OPERATION_PRODUCER_SCHEMA,
                "operation_occurrence_root": primary,
                "execution_terminal_receipt_root": terminal_root,
                "candidate_occurrence_root": secondary,
            }
        )
    elif partition == "temporal_event":
        expected_fields = frozenset(
            {
                "variant",
                "producer_root",
                "input_occurrence",
                "event_occurrence_root",
            }
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "temporal-event producer fields are not exact",
            )
        input_root, coordinate = _input_occurrence(
            row["input_occurrence"],
            path=f"{path}.input_occurrence",
            expected_kind="temporal_event",
        )
        primary = _root(
            row["event_occurrence_root"],
            path=f"{path}.event_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        terminal_root = primary
        expected_root = _identity_hash(
            {"schema": _EVENT_PRODUCER_SCHEMA, "event_occurrence_root": primary}
        )
    elif partition == "migration":
        expected_fields = frozenset(
            {"variant", "producer_root", "migration_occurrence_root"}
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "migration producer fields are not exact",
            )
        primary = _root(
            row["migration_occurrence_root"],
            path=f"{path}.migration_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        expected_root = _identity_hash(
            {
                "schema": _MIGRATION_PRODUCER_SCHEMA,
                "migration_occurrence_root": primary,
            }
        )
    else:
        expected_fields = frozenset(
            {"variant", "producer_root", "contribution_occurrence_root"}
        )
        if frozenset(row) != expected_fields:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                path,
                "committed-contribution producer fields are not exact",
            )
        primary = _root(
            row["contribution_occurrence_root"],
            path=f"{path}.contribution_occurrence_root",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        expected_root = _identity_hash(
            {
                "schema": _CONTRIBUTION_PRODUCER_SCHEMA,
                "contribution_occurrence_root": primary,
            }
        )
    if producer_root != expected_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            f"{path}.producer_root",
            "producer root does not independently recompute",
        )
    return _ProducerFact(
        variant=partition,
        producer_root=producer_root,
        input_occurrence_root=input_root,
        terminal_receipt_root=terminal_root,
        occurrence_coordinate=coordinate,
        seed_kind=seed_kind,
        primary_fact_root=primary,
        secondary_fact_root=secondary,
        tertiary_fact_root=tertiary,
    )


def _declared_population(
    value: Primitive,
) -> tuple[tuple[_ProducerFact, ...], tuple[int, int, int, int, int]]:
    row = _mapping(
        value,
        path="account.declared_population",
        fields=frozenset({"schema", "population_root", "partitions"}),
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    if row["schema"] != _DECLARED_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.declared_population.schema",
            "declared-population schema is incorrect",
        )
    partitions = _mapping(
        row["partitions"],
        path="account.declared_population.partitions",
        fields=frozenset(_PARTITIONS),
        code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
    )
    facts: list[_ProducerFact] = []
    counts: list[int] = []
    roots_by_partition: dict[str, list[str]] = {}
    operation_coordinates: set[int] = set()
    event_refs: set[bytes] = set()
    for partition in _PARTITIONS:
        members = _list(
            partitions[partition],
            path=f"account.declared_population.partitions.{partition}",
            code=TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
        )
        _require_sorted(
            members,
            path=f"account.declared_population.partitions.{partition}",
        )
        if partition in {"migration", "committed_contribution"} and members:
            _fail(
                TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                f"account.declared_population.partitions.{partition}",
                "current profile requires this declared partition to be empty",
            )
        partition_roots: list[str] = []
        for index, member in enumerate(members):
            fact = _producer_fact(
                member,
                partition=partition,
                path=(
                    f"account.declared_population.partitions.{partition}[{index}]"
                ),
            )
            facts.append(fact)
            partition_roots.append(fact.producer_root)
            if partition == "operation":
                coordinate = fact.occurrence_coordinate
                if coordinate is None:
                    raise _VerifierInvariantError(
                        "operation producer fact lacks its checked occurrence coordinate"
                    )
                if coordinate in operation_coordinates:
                    _fail(
                        TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                        "account.declared_population.partitions.operation",
                        "operation occurrence coordinates must be unique",
                    )
                operation_coordinates.add(coordinate)
            if partition == "temporal_event":
                member_key = _canonical_bytes(member)
                if member_key in event_refs:
                    _fail(
                        TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
                        "account.declared_population.partitions.temporal_event",
                        "temporal-event occurrence refs must be unique",
                    )
                event_refs.add(member_key)
        roots_by_partition[partition] = partition_roots
        counts.append(len(members))
    all_roots = [fact.producer_root for fact in facts]
    if len(all_roots) != len(set(all_roots)):
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            "account.declared_population.partitions",
            "producer roots must be globally unique",
        )
    expected_population_root = _identity_hash(
        {
            "schema": _DECLARED_POPULATION_ROOT_SCHEMA,
            "base": sorted(roots_by_partition["base"]),
            "operation": sorted(roots_by_partition["operation"]),
            "temporal_event": sorted(roots_by_partition["temporal_event"]),
            "migration": sorted(roots_by_partition["migration"]),
            "committed_contribution": sorted(
                roots_by_partition["committed_contribution"]
            ),
        }
    )
    if row["population_root"] != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.DECLARED_POPULATION,
            "account.declared_population.population_root",
            "declared population root does not independently recompute",
        )
    base_count, operation_count, event_count, migration_count, contribution_count = (
        counts
    )
    return tuple(facts), (
        base_count,
        operation_count,
        event_count,
        migration_count,
        contribution_count,
    )


_ROLE_SUBJECT_VARIANT = {
    "base_structural_seed": "TimelineBaseStructuralSeedOutputSubject",
    "base_title_or_facet_seed": "TimelineBaseTitleOrFacetSeedOutputSubject",
    "operation_primary": "TimelineOperationPrimaryOutputSubject",
    "payload_descendant": "TimelinePayloadDescendantOutputSubject",
    "renumber_source": "TimelineRenumberSourceOutputSubject",
    "renumber_destination": "TimelineRenumberDestinationOutputSubject",
    "ancestor_derived_descendant": (
        "TimelineAncestorDerivedDescendantOutputSubject"
    ),
    "temporal_event_output": "TimelineTemporalEventOutputSubject",
}


def _subject_intrinsic_facts(
    producer: _ProducerFact,
    *,
    output_role: str,
    path: str,
) -> dict[str, Primitive]:
    if output_role == "base_structural_seed":
        if producer.variant != "base" or producer.seed_kind != "structural":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "base structural role does not match its producer",
            )
        return {
            "base_occurrence_root": producer.primary_fact_root,
            "terminal_receipt_root": producer.terminal_receipt_root,
            "seed_kind": "structural",
        }
    if output_role == "base_title_or_facet_seed":
        if producer.variant != "base" or producer.seed_kind != "title_or_facet":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "base title/facet role does not match its producer",
            )
        return {
            "base_occurrence_root": producer.primary_fact_root,
            "terminal_receipt_root": producer.terminal_receipt_root,
            "seed_kind": "title_or_facet",
        }
    if output_role == "temporal_event_output":
        if producer.variant != "temporal_event":
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                path,
                "temporal-event role does not match its producer",
            )
        return {"event_occurrence_root": producer.primary_fact_root}
    if producer.variant != "operation":
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
            path,
            "operation role does not match its producer",
        )
    return {
        "operation_occurrence_root": producer.primary_fact_root,
        "execution_terminal_receipt_root": producer.terminal_receipt_root,
        "candidate_occurrence_root": producer.secondary_fact_root,
    }


def _produced_outputs(
    value: Primitive,
    *,
    producers: tuple[_ProducerFact, ...],
) -> tuple[tuple[_ProducedFact, ...], list[Primitive]]:
    row = _mapping(
        value,
        path="account.produced_outputs",
        fields=frozenset(
            {"schema", "population_root", "rows", "output_occurrence_terminals"}
        ),
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    if row["schema"] != _PRODUCED_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.produced_outputs.schema",
            "produced-output schema is incorrect",
        )
    rows = _list(
        row["rows"],
        path="account.produced_outputs.rows",
        code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
    )
    _require_sorted(rows, path="account.produced_outputs.rows")
    producer_by_root = {producer.producer_root: producer for producer in producers}
    facts: list[_ProducedFact] = []
    occurrence_ids: set[str] = set()
    row_identities: set[str] = set()
    row_roots: list[str] = []
    for index, row_value in enumerate(rows):
        path = f"account.produced_outputs.rows[{index}]"
        produced = _mapping(
            row_value,
            path=path,
            fields=frozenset(
                {
                    "row_identity",
                    "row_root",
                    "producer_root",
                    "output_role",
                    "output_subject",
                    "output_occurrence_id",
                    "address",
                    "initial_version_commitment",
                    "final_version_commitment",
                    "enrichment_chain_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        producer_root = _root(
            produced["producer_root"],
            path=f"{path}.producer_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if producer_root not in producer_by_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.producer_root",
                "produced row names an undeclared producer",
            )
        producer = producer_by_root[producer_root]
        output_role = _text(
            produced["output_role"],
            path=f"{path}.output_role",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
        )
        if output_role not in _ROLE_SUBJECT_VARIANT:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                f"{path}.output_role",
                "output role is not in the closed role family",
            )
        address = _address(produced["address"], path=f"{path}.address")
        subject = _mapping(
            produced["output_subject"],
            path=f"{path}.output_subject",
            fields=frozenset({"variant", "identity_root"}),
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
        )
        if subject["variant"] != _ROLE_SUBJECT_VARIANT[output_role]:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                f"{path}.output_subject.variant",
                "output-subject variant does not match the output role",
            )
        intrinsic_facts = _subject_intrinsic_facts(
            producer,
            output_role=output_role,
            path=f"{path}.output_subject",
        )
        expected_subject_root = _identity_hash(
            {
                "schema": _OUTPUT_SUBJECT_SCHEMA,
                "output_role": output_role,
                "address": address,
                "intrinsic_facts": intrinsic_facts,
            }
        )
        subject_root = _root(
            subject["identity_root"],
            path=f"{path}.output_subject.identity_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
        )
        if subject_root != expected_subject_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_SUBJECT,
                f"{path}.output_subject.identity_root",
                "output-subject root does not independently recompute",
            )
        initial_commitment = _root(
            produced["initial_version_commitment"],
            path=f"{path}.initial_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        final_commitment = _root(
            produced["final_version_commitment"],
            path=f"{path}.final_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        enrichment_root = _optional_root(
            produced["enrichment_chain_root"],
            path=f"{path}.enrichment_chain_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if enrichment_root is None and initial_commitment != final_commitment:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.final_version_commitment",
                "unenriched row changed its final version commitment",
            )
        expected_output_id = _identity_hash(
            {
                "schema": _OUTPUT_KEY_SCHEMA,
                "producer_root": producer_root,
                "output_role": output_role,
                "output_subject_identity_root": subject_root,
                "address": address,
                "final_version_root": final_commitment,
            }
        )
        output_id = _root(
            produced["output_occurrence_id"],
            path=f"{path}.output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if output_id != expected_output_id:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.output_occurrence_id",
                "output key does not independently recompute",
            )
        expected_row_identity = _identity_hash(
            {"schema": _ROW_IDENTITY_SCHEMA, "output_key_root": output_id}
        )
        row_identity = _root(
            produced["row_identity"],
            path=f"{path}.row_identity",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        row_root = _root(
            produced["row_root"],
            path=f"{path}.row_root",
            code=TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
        )
        if row_identity != expected_row_identity:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                f"{path}.row_identity",
                "produced row identity does not independently recompute",
            )
        if output_id in occurrence_ids or row_identity in row_identities:
            _fail(
                TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
                path,
                "produced occurrence and row identities must be unique",
            )
        occurrence_ids.add(output_id)
        row_identities.add(row_identity)
        row_roots.append(row_root)
        facts.append(
            _ProducedFact(
                producer_root=producer_root,
                output_role=output_role,
                output_subject_root=subject_root,
                output_occurrence_id=output_id,
                address_preimage=_canonical_bytes(address),
                initial_version_commitment=initial_commitment,
                final_version_commitment=final_commitment,
                enrichment_chain_root=enrichment_root,
                row_identity=row_identity,
                row_root=row_root,
            )
        )
    expected_population_root = _identity_hash(
        {"schema": _PRODUCED_POPULATION_SCHEMA, "row_roots": sorted(row_roots)}
    )
    if row["population_root"] != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.OUTPUT_KEY,
            "account.produced_outputs.population_root",
            "produced population root does not independently recompute",
        )
    terminals = _list(
        row["output_occurrence_terminals"],
        path="account.produced_outputs.output_occurrence_terminals",
        code=TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
    )
    return tuple(facts), terminals


def _production_joins(
    value: Primitive,
    *,
    producers: tuple[_ProducerFact, ...],
    produced: tuple[_ProducedFact, ...],
) -> _ProductionJoinVerification:
    row = _mapping(
        value,
        path="account.production_joins",
        fields=frozenset(
            {
                "schema",
                "population_root",
                "joins",
                "enrichment_population_root",
                "enrichment_joins",
            }
        ),
        code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
    )
    if row["schema"] != _PRODUCTION_JOIN_SCHEMA + ".frozen_account.v1":
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.production_joins.schema",
            "production-join account schema is incorrect",
        )
    joins = _list(
        row["joins"],
        path="account.production_joins.joins",
        code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
    )
    enrichment_rows = _list(
        row["enrichment_joins"],
        path="account.production_joins.enrichment_joins",
        code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
    )
    _require_sorted(joins, path="account.production_joins.joins")
    _require_sorted(enrichment_rows, path="account.production_joins.enrichment_joins")
    writable = {
        producer.producer_root: producer
        for producer in producers
        if producer.variant in _WRITABLE_PARTITIONS
    }
    produced_by_producer: dict[str, list[tuple[str, str]]] = {
        producer_root: [] for producer_root in writable
    }
    for produced_row in produced:
        if produced_row.producer_root not in produced_by_producer:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                "account.produced_outputs.rows",
                "produced row has no writable producer terminal",
            )
        produced_by_producer[produced_row.producer_root].append(
            (produced_row.row_identity, produced_row.row_root)
        )
    enrichment_roots: list[str] = []
    enrichment_by_event: dict[str, list[str]] = {}
    enrichment_by_creator: dict[str, list[str]] = {}
    for index, enrichment_value in enumerate(enrichment_rows):
        path = f"account.production_joins.enrichment_joins[{index}]"
        enrichment = _mapping(
            enrichment_value,
            path=path,
            fields=frozenset(
                {
                    "temporal_event_producer_root",
                    "creator_producer_root",
                    "address",
                    "before_version_root",
                    "after_version_root",
                    "changed_fields",
                    "enrichment_join_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        event_root = _root(
            enrichment["temporal_event_producer_root"],
            path=f"{path}.temporal_event_producer_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        creator_root = _root(
            enrichment["creator_producer_root"],
            path=f"{path}.creator_producer_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        before_root = _root(
            enrichment["before_version_root"],
            path=f"{path}.before_version_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        after_root = _root(
            enrichment["after_version_root"],
            path=f"{path}.after_version_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if (
            event_root not in writable
            or writable[event_root].variant != "temporal_event"
            or creator_root not in writable
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                path,
                "enrichment producers are not exact declared writable members",
            )
        address = _address(enrichment["address"], path=f"{path}.address")
        changed = _list(
            enrichment["changed_fields"],
            path=f"{path}.changed_fields",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        changed_text = tuple(
            _text(
                item,
                path=f"{path}.changed_fields[{changed_index}]",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            for changed_index, item in enumerate(changed)
        )
        expected_changed = tuple(
            name for name in ("expires", "variant_kind") if name in changed_text
        )
        if not changed_text or changed_text != expected_changed:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.changed_fields",
                "enrichment fields must be a nonempty canonical subset",
            )
        expected_join_root = _identity_hash(
            {
                "schema": _ENRICHMENT_JOIN_SCHEMA,
                "temporal_event_producer_root": event_root,
                "creator_producer_root": creator_root,
                "address": address,
                "before_version_root": before_root,
                "after_version_root": after_root,
                "changed_fields": list(changed_text),
            }
        )
        join_root = _root(
            enrichment["enrichment_join_root"],
            path=f"{path}.enrichment_join_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if join_root != expected_join_root or join_root in enrichment_roots:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.enrichment_join_root",
                "enrichment join root is duplicate or does not recompute",
            )
        enrichment_roots.append(join_root)
        if event_root not in enrichment_by_event:
            enrichment_by_event[event_root] = []
        enrichment_by_event[event_root].append(join_root)
        if creator_root not in enrichment_by_creator:
            enrichment_by_creator[creator_root] = []
        enrichment_by_creator[creator_root].append(join_root)
    expected_enrichment_population = _identity_hash(
        {
            "schema": _ENRICHMENT_JOIN_SCHEMA + ".population",
            "join_roots": sorted(enrichment_roots),
        }
    )
    if row["enrichment_population_root"] != expected_enrichment_population:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            "account.production_joins.enrichment_population_root",
            "enrichment population root does not independently recompute",
        )
    seen_producers: set[str] = set()
    join_roots: list[str] = []
    zero_count = 0
    for index, join_value in enumerate(joins):
        path = f"account.production_joins.joins[{index}]"
        join = _mapping(
            join_value,
            path=path,
            fields=frozenset(
                {
                    "producer_root",
                    "input_occurrence_root",
                    "terminal_receipt_root",
                    "produced_rows",
                    "enrichment_join_roots",
                    "output_count",
                    "enrichment_count",
                    "join_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        producer_root = _root(
            join["producer_root"],
            path=f"{path}.producer_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if producer_root not in writable or producer_root in seen_producers:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCER_TERMINAL,
                f"{path}.producer_root",
                "producer terminal is undeclared or duplicated",
            )
        seen_producers.add(producer_root)
        producer = writable[producer_root]
        if (
            join["input_occurrence_root"] != producer.primary_fact_root
            or join["terminal_receipt_root"] != producer.terminal_receipt_root
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCER_TERMINAL,
                path,
                "terminal input or receipt root does not match its producer",
            )
        produced_rows = _list(
            join["produced_rows"],
            path=f"{path}.produced_rows",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        observed_pairs: list[tuple[str, str]] = []
        for pair_index, pair_value in enumerate(produced_rows):
            pair = _mapping(
                pair_value,
                path=f"{path}.produced_rows[{pair_index}]",
                fields=frozenset({"row_identity", "row_root"}),
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            identity = _root(
                pair["row_identity"],
                path=f"{path}.produced_rows[{pair_index}].row_identity",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            root = _root(
                pair["row_root"],
                path=f"{path}.produced_rows[{pair_index}].row_root",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            observed_pairs.append((identity, root))
        expected_pairs = sorted(produced_by_producer[producer_root])
        if observed_pairs != expected_pairs:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.produced_rows",
                "producer terminal does not conserve its produced rows",
            )
        output_count = _integer(
            join["output_count"],
            path=f"{path}.output_count",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if output_count != len(observed_pairs):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.output_count",
                "producer output count does not match produced rows",
            )
        if output_count == 0:
            zero_count += 1
        join_enrichment_values = _list(
            join["enrichment_join_roots"],
            path=f"{path}.enrichment_join_roots",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        join_enrichment = [
            _text(
                item,
                path=f"{path}.enrichment_join_roots[{root_index}]",
                code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            )
            for root_index, item in enumerate(join_enrichment_values)
        ]
        expected_join_enrichment = sorted(
            enrichment_by_event[producer_root]
            if producer_root in enrichment_by_event
            else []
        )
        if join_enrichment != expected_join_enrichment:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.enrichment_join_roots",
                "event producer terminal does not conserve enrichment joins",
            )
        enrichment_count = _integer(
            join["enrichment_count"],
            path=f"{path}.enrichment_count",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if enrichment_count != len(join_enrichment):
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.enrichment_count",
                "producer enrichment count does not match enrichment roots",
            )
        expected_join_root = _identity_hash(
            {
                "schema": _PRODUCTION_JOIN_SCHEMA,
                "producer_root": producer_root,
                "input_occurrence_root": producer.primary_fact_root,
                "terminal_receipt_root": producer.terminal_receipt_root,
                "produced_row_identities": [identity for identity, _ in observed_pairs],
                "produced_row_roots": [root for _, root in observed_pairs],
                "enrichment_join_roots": join_enrichment,
            }
        )
        join_root = _root(
            join["join_root"],
            path=f"{path}.join_root",
            code=TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
        )
        if join_root != expected_join_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                f"{path}.join_root",
                "production join root does not independently recompute",
            )
        join_roots.append(join_root)
    if seen_producers != set(writable):
        _fail(
            TimelineOutputVerificationDisagreementCode.PRODUCER_TERMINAL,
            "account.production_joins.joins",
            "every declared writable producer must have exactly one terminal",
        )
    expected_join_population = _identity_hash(
        {
            "schema": _PRODUCTION_JOIN_SCHEMA + ".population",
            "join_roots": sorted(join_roots),
        }
    )
    if row["population_root"] != expected_join_population:
        _fail(
            TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
            "account.production_joins.population_root",
            "production-join population root does not independently recompute",
        )
    for produced_row in produced:
        chain_root = produced_row.enrichment_chain_root
        creator_roots = (
            enrichment_by_creator[produced_row.producer_root]
            if produced_row.producer_root in enrichment_by_creator
            else []
        )
        if chain_root is None:
            if creator_roots:
                _fail(
                    TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                    "account.produced_outputs.rows",
                    "produced row omitted its retained enrichment chain",
                )
        elif chain_root not in creator_roots:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRODUCTION_JOIN,
                "account.produced_outputs.rows",
                "produced row names an unjoined enrichment chain",
            )
    return _ProductionJoinVerification(
        producer_terminal_count=len(joins),
        zero_output_producer_terminal_count=zero_count,
    )


def _transformation_fact(value: Primitive, *, path: str) -> _TransformationFact:
    row = _mapping(
        value,
        path=path,
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    if "variant" not in row or "address" not in row or "writer_subject" not in row:
        _fail(
            TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            path,
            "transformation lacks its closed common fields",
        )
    variant = _text(
        row["variant"],
        path=f"{path}.variant",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    address = _address(row["address"], path=f"{path}.address")
    _mapping(
        row["writer_subject"],
        path=f"{path}.writer_subject",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    predecessor_id: str | None = None
    predecessor_commitment: str | None = None
    successor_id: str | None = None
    successor_commitment: str | None = None
    additional: list[tuple[str, str]] = []
    if variant == "origin_installation":
        expected = frozenset(
            {
                "variant",
                "writer_subject",
                "preimage",
                "address",
                "successor_output_occurrence_id",
                "successor_version_commitment",
            }
        )
        if frozenset(row) != expected:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "origin-installation fields are not exact",
            )
        preimage = _mapping(
            row["preimage"],
            path=f"{path}.preimage",
            fields=frozenset({"address", "outputs"}),
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        if _canonical_bytes(
            _address(preimage["address"], path=f"{path}.preimage.address")
        ) != _canonical_bytes(address):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                f"{path}.preimage.address",
                "origin preimage address does not match transformation address",
            )
        outputs = _list(
            preimage["outputs"],
            path=f"{path}.preimage.outputs",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        for index, output_value in enumerate(outputs):
            output = _mapping(
                output_value,
                path=f"{path}.preimage.outputs[{index}]",
                fields=frozenset(
                    {"output_occurrence_id", "version_commitment", "output_role"}
                ),
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            output_id = _root(
                output["output_occurrence_id"],
                path=f"{path}.preimage.outputs[{index}].output_occurrence_id",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            commitment = _root(
                output["version_commitment"],
                path=f"{path}.preimage.outputs[{index}].version_commitment",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            _text(
                output["output_role"],
                path=f"{path}.preimage.outputs[{index}].output_role",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            additional.append((output_id, commitment))
        successor_id = _root(
            row["successor_output_occurrence_id"],
            path=f"{path}.successor_output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        successor_commitment = _root(
            row["successor_version_commitment"],
            path=f"{path}.successor_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
    elif variant in {"successor_replacement", "successor_enrichment"}:
        common = {
            "variant",
            "writer_subject",
            "address",
            "predecessor_output_occurrence_id",
            "predecessor_version_commitment",
            "successor_output_occurrence_id",
            "successor_version_commitment",
        }
        if variant == "successor_enrichment":
            common.update({"creator_producer_root", "changed_fields"})
        if frozenset(row) != frozenset(common):
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "successor transformation fields are not exact",
            )
        predecessor_id = _root(
            row["predecessor_output_occurrence_id"],
            path=f"{path}.predecessor_output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        predecessor_commitment = _root(
            row["predecessor_version_commitment"],
            path=f"{path}.predecessor_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        successor_id = _root(
            row["successor_output_occurrence_id"],
            path=f"{path}.successor_output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        successor_commitment = _root(
            row["successor_version_commitment"],
            path=f"{path}.successor_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        if predecessor_id == successor_id:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "successor transformation must change output occurrence identity",
            )
        if variant == "successor_enrichment":
            _root(
                row["creator_producer_root"],
                path=f"{path}.creator_producer_root",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            changed = _list(
                row["changed_fields"],
                path=f"{path}.changed_fields",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            changed_names = tuple(
                _text(
                    item,
                    path=f"{path}.changed_fields[{index}]",
                    code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                )
                for index, item in enumerate(changed)
            )
            expected_changed = tuple(
                name for name in ("expires", "variant_kind") if name in changed_names
            )
            if not changed_names or changed_names != expected_changed:
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    f"{path}.changed_fields",
                    "successor enrichment fields are not canonical",
                )
    elif variant == "chronological_resealing":
        expected = frozenset(
            {
                "variant",
                "writer_subject",
                "address",
                "before_output_occurrence_ids",
                "before_version_commitments",
                "after_output_occurrence_ids",
                "after_version_commitments",
            }
        )
        if frozenset(row) != expected:
            _fail(
                TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                path,
                "chronological resealing fields are not exact",
            )
        for side in ("before", "after"):
            ids = _list(
                row[f"{side}_output_occurrence_ids"],
                path=f"{path}.{side}_output_occurrence_ids",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            commitments = _list(
                row[f"{side}_version_commitments"],
                path=f"{path}.{side}_version_commitments",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            if len(ids) != len(commitments):
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    path,
                    "chronological resealing ids and commitments must align",
                )
            side_pairs: list[tuple[str, str]] = []
            for index, (id_value, commitment_value) in enumerate(
                zip(ids, commitments, strict=True)
            ):
                output_id = _root(
                    id_value,
                    path=f"{path}.{side}_output_occurrence_ids[{index}]",
                    code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                )
                commitment = _root(
                    commitment_value,
                    path=f"{path}.{side}_version_commitments[{index}]",
                    code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                )
                side_pairs.append((output_id, commitment))
            if side == "after":
                additional.extend(side_pairs)
    else:
        _fail(
            TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            f"{path}.variant",
            "transformation variant is not closed",
        )
    return _TransformationFact(
        variant=variant,
        address_preimage=_canonical_bytes(address),
        predecessor_output_occurrence_id=predecessor_id,
        predecessor_version_commitment=predecessor_commitment,
        successor_output_occurrence_id=successor_id,
        successor_version_commitment=successor_commitment,
        additional_outputs=tuple(additional),
    )


def _transformations_and_receipts(
    transformations_value: Primitive,
    writer_receipts_value: Primitive,
) -> tuple[tuple[_TransformationFact, ...], tuple[dict[str, Primitive], ...]]:
    transformations = _mapping(
        transformations_value,
        path="account.transformations",
        fields=frozenset({"schema", "transformations"}),
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    if transformations["schema"] != _TRANSFORMATION_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.transformations.schema",
            "transformation schema is incorrect",
        )
    rows = _list(
        transformations["transformations"],
        path="account.transformations.transformations",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    _require_sorted(rows, path="account.transformations.transformations")
    facts = tuple(
        _transformation_fact(
            value,
            path=f"account.transformations.transformations[{index}]",
        )
        for index, value in enumerate(rows)
    )
    writer = _mapping(
        writer_receipts_value,
        path="account.writer_coordinate_receipts",
        fields=frozenset({"schema", "receipts"}),
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    if writer["schema"] != _WRITER_RECEIPT_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.writer_coordinate_receipts.schema",
            "writer-receipt schema is incorrect",
        )
    receipts = _list(
        writer["receipts"],
        path="account.writer_coordinate_receipts.receipts",
        code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
    )
    _require_sorted(receipts, path="account.writer_coordinate_receipts.receipts")
    receipt_transformations: list[Primitive] = []
    receipt_rows: list[dict[str, Primitive]] = []
    for index, receipt_value in enumerate(receipts):
        path = f"account.writer_coordinate_receipts.receipts[{index}]"
        receipt = _mapping(
            receipt_value,
            path=path,
            fields=frozenset({"transformation", "coordinate_receipts"}),
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        _transformation_fact(receipt["transformation"], path=f"{path}.transformation")
        receipt_transformations.append(receipt["transformation"])
        coordinates = _list(
            receipt["coordinate_receipts"],
            path=f"{path}.coordinate_receipts",
            code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
        )
        _require_sorted(coordinates, path=f"{path}.coordinate_receipts")
        for coordinate_index, coordinate_value in enumerate(coordinates):
            coordinate_path = f"{path}.coordinate_receipts[{coordinate_index}]"
            coordinate = _mapping(
                coordinate_value,
                path=coordinate_path,
                fields=frozenset(
                    {
                        "address",
                        "output_occurrence_id",
                        "version_commitment",
                        "before_coordinate",
                        "after_coordinate",
                    }
                ),
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            _address(coordinate["address"], path=f"{coordinate_path}.address")
            _root(
                coordinate["output_occurrence_id"],
                path=f"{coordinate_path}.output_occurrence_id",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            _root(
                coordinate["version_commitment"],
                path=f"{coordinate_path}.version_commitment",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            before = _optional_integer(
                coordinate["before_coordinate"],
                path=f"{coordinate_path}.before_coordinate",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            after = _optional_integer(
                coordinate["after_coordinate"],
                path=f"{coordinate_path}.after_coordinate",
                code=TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            )
            if before is None and after is None:
                _fail(
                    TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
                    coordinate_path,
                    "coordinate receipt must name a before or after coordinate",
                )
        receipt_rows.append(receipt)
    if sorted(receipt_transformations, key=_canonical_bytes) != rows:
        _fail(
            TimelineOutputVerificationDisagreementCode.TRANSFORMATION,
            "account.writer_coordinate_receipts.receipts",
            "writer receipts and transformation population must be bijective",
        )
    return facts, tuple(receipt_rows)


def _serving_and_placements(
    serving_value: Primitive,
    value_preimage: Primitive,
    occurrence_preimage: Primitive,
) -> tuple[tuple[_PlacementFact, ...], list[Primitive]]:
    serving = _mapping(
        serving_value,
        path="serving_value_map_projection",
        fields=frozenset({"schema", "timelines"}),
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    if serving["schema"] != _SERVING_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "serving_value_map_projection.schema",
            "serving projection schema is incorrect",
        )
    value_root = _mapping(
        value_preimage,
        path="root_inventory.value_map.canonical_preimage",
        fields=frozenset({"schema", "profile", "timelines"}),
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    occurrence_root = _mapping(
        occurrence_preimage,
        path="root_inventory.occurrence_mapping.canonical_preimage",
        fields=frozenset({"schema", "profile", "placements"}),
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    serving_rows = _list(
        serving["timelines"],
        path="serving_value_map_projection.timelines",
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    value_rows = _list(
        value_root["timelines"],
        path="root_inventory.value_map.canonical_preimage.timelines",
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    placement_rows = _list(
        occurrence_root["placements"],
        path="root_inventory.occurrence_mapping.canonical_preimage.placements",
        code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
    )
    expected_values: list[Primitive] = []
    expected_placement_join: list[Primitive] = []
    address_keys: list[bytes] = []
    for timeline_index, timeline_value in enumerate(serving_rows):
        path = f"serving_value_map_projection.timelines[{timeline_index}]"
        timeline = _mapping(
            timeline_value,
            path=path,
            fields=frozenset({"address", "versions"}),
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        address = _address(timeline["address"], path=f"{path}.address")
        address_key = _canonical_bytes(address)
        if address_key in address_keys:
            _fail(
                TimelineOutputVerificationDisagreementCode.PLACEMENT,
                f"{path}.address",
                "serving addresses must be unique",
            )
        address_keys.append(address_key)
        versions = _list(
            timeline["versions"],
            path=f"{path}.versions",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        commitments: list[str] = []
        for coordinate, version_value in enumerate(versions):
            version = _intrinsic_version(
                version_value,
                path=f"{path}.versions[{coordinate}]",
            )
            commitment = _identity_hash(version)
            commitments.append(commitment)
            expected_placement_join.append(
                {
                    "address": address,
                    "coordinate": coordinate,
                    "final_version_commitment": commitment,
                }
            )
        expected_values.append(
            {"address": address, "final_version_commitments": commitments}
        )
    if address_keys != sorted(address_keys):
        _fail(
            TimelineOutputVerificationDisagreementCode.PLACEMENT,
            "serving_value_map_projection.timelines",
            "serving timelines must use canonical address order",
        )
    if value_rows != expected_values:
        _fail(
            TimelineOutputVerificationDisagreementCode.PLACEMENT,
            "root_inventory.value_map.canonical_preimage.timelines",
            "value-map commitments do not reconstruct from serving versions",
        )
    placements: list[_PlacementFact] = []
    observed_join: list[Primitive] = []
    output_ids: set[str] = set()
    for index, placement_value in enumerate(placement_rows):
        path = f"root_inventory.occurrence_mapping.canonical_preimage.placements[{index}]"
        placement = _mapping(
            placement_value,
            path=path,
            fields=frozenset(
                {
                    "address",
                    "coordinate",
                    "output_occurrence_id",
                    "final_version_commitment",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        address = _address(placement["address"], path=f"{path}.address")
        coordinate = _integer(
            placement["coordinate"],
            path=f"{path}.coordinate",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        output_id = _root(
            placement["output_occurrence_id"],
            path=f"{path}.output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        commitment = _root(
            placement["final_version_commitment"],
            path=f"{path}.final_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.PLACEMENT,
        )
        if output_id in output_ids:
            _fail(
                TimelineOutputVerificationDisagreementCode.PLACEMENT,
                f"{path}.output_occurrence_id",
                "final placement output occurrence IDs must be unique",
            )
        output_ids.add(output_id)
        observed_join.append(
            {
                "address": address,
                "coordinate": coordinate,
                "final_version_commitment": commitment,
            }
        )
        placements.append(
            _PlacementFact(
                address_preimage=_canonical_bytes(address),
                coordinate=coordinate,
                output_occurrence_id=output_id,
                final_version_commitment=commitment,
            )
        )
    if observed_join != expected_placement_join:
        _fail(
            TimelineOutputVerificationDisagreementCode.PLACEMENT,
            "root_inventory.occurrence_mapping.canonical_preimage.placements",
            "placement relation is not bijective with serving coordinates",
        )
    return tuple(placements), placement_rows


def _terminal_dispositions(
    terminal_values: list[Primitive],
    *,
    produced: tuple[_ProducedFact, ...],
    placements: tuple[_PlacementFact, ...],
    transformations: tuple[_TransformationFact, ...],
) -> None:
    commitments: dict[str, str] = {}
    successors: dict[str, str] = {}

    def record(output_id: str, commitment: str, *, path: str) -> None:
        if output_id in commitments and commitments[output_id] != commitment:
            _fail(
                TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
                path,
                "one output occurrence carries conflicting commitments",
            )
        commitments[output_id] = commitment

    for fact in produced:
        record(
            fact.output_occurrence_id,
            fact.final_version_commitment,
            path="account.produced_outputs.rows",
        )
    for placement in placements:
        record(
            placement.output_occurrence_id,
            placement.final_version_commitment,
            path="root_inventory.occurrence_mapping.canonical_preimage.placements",
        )
    for fact in transformations:
        predecessor_id = fact.predecessor_output_occurrence_id
        predecessor_commitment = fact.predecessor_version_commitment
        if (predecessor_id is None) != (predecessor_commitment is None):
            raise _VerifierInvariantError(
                "transformation predecessor identity and commitment must be paired"
            )
        if predecessor_id is not None and predecessor_commitment is not None:
            record(
                predecessor_id,
                predecessor_commitment,
                path="account.transformations",
            )
        successor_id = fact.successor_output_occurrence_id
        successor_commitment = fact.successor_version_commitment
        if (successor_id is None) != (successor_commitment is None):
            raise _VerifierInvariantError(
                "transformation successor identity and commitment must be paired"
            )
        if successor_id is not None and successor_commitment is not None:
            record(
                successor_id,
                successor_commitment,
                path="account.transformations",
            )
        for output_id, commitment in fact.additional_outputs:
            record(output_id, commitment, path="account.transformations")
        if (
            predecessor_id is not None
            and successor_id is not None
        ):
            if predecessor_id in successors and successors[predecessor_id] != successor_id:
                _fail(
                    TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
                    "account.transformations",
                    "one output occurrence has conflicting successors",
                )
            successors[predecessor_id] = successor_id
    final_ids = {placement.output_occurrence_id for placement in placements}
    expected: list[Primitive] = []
    for output_id in sorted(commitments):
        if output_id in final_ids:
            disposition: Primitive = {"kind": "final_map_member"}
        elif output_id in successors:
            disposition = {
                "kind": "superseded_by",
                "successor_output_occurrence_id": successors[output_id],
            }
        else:
            _fail(
                TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
                "account.produced_outputs.output_occurrence_terminals",
                "non-final output occurrence lacks an exact successor terminal",
            )
        expected.append(
            {
                "output_occurrence_id": output_id,
                "version_commitment": commitments[output_id],
                "terminal_disposition": disposition,
            }
        )
    if terminal_values != expected:
        _fail(
            TimelineOutputVerificationDisagreementCode.TERMINAL_DISPOSITION,
            "account.produced_outputs.output_occurrence_terminals",
            "terminal dispositions do not independently reconstruct",
        )


def _reconciliation(
    value: Primitive,
    *,
    placements: tuple[_PlacementFact, ...],
    produced: tuple[_ProducedFact, ...],
) -> int:
    row = _mapping(
        value,
        path="account.reconciliation_receipts",
        fields=frozenset({"schema", "population_root", "receipts"}),
        code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
    )
    if row["schema"] != _RECONCILIATION_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.reconciliation_receipts.schema",
            "reconciliation schema is incorrect",
        )
    receipts = _list(
        row["receipts"],
        path="account.reconciliation_receipts.receipts",
        code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
    )
    _require_sorted(receipts, path="account.reconciliation_receipts.receipts")
    placement_by_id = {
        placement.output_occurrence_id: placement for placement in placements
    }
    produced_pairs = {
        (produced_row.row_identity, produced_row.row_root)
        for produced_row in produced
    }
    seen_ids: set[str] = set()
    receipt_roots: list[str] = []
    for index, receipt_value in enumerate(receipts):
        path = f"account.reconciliation_receipts.receipts[{index}]"
        receipt = _mapping(
            receipt_value,
            path=path,
            fields=frozenset(
                {
                    "address",
                    "output_occurrence_id",
                    "final_version_commitment",
                    "map_occurrence_root",
                    "produced_row_identity",
                    "produced_row_root",
                    "receipt_root",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        address = _address(receipt["address"], path=f"{path}.address")
        output_id = _root(
            receipt["output_occurrence_id"],
            path=f"{path}.output_occurrence_id",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        commitment = _root(
            receipt["final_version_commitment"],
            path=f"{path}.final_version_commitment",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        row_identity = _root(
            receipt["produced_row_identity"],
            path=f"{path}.produced_row_identity",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        produced_root = _root(
            receipt["produced_row_root"],
            path=f"{path}.produced_row_root",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        if output_id not in placement_by_id or output_id in seen_ids:
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                f"{path}.output_occurrence_id",
                "reconciliation output is absent from or duplicated in placements",
            )
        placement = placement_by_id[output_id]
        if (
            _canonical_bytes(address) != placement.address_preimage
            or commitment != placement.final_version_commitment
            or (row_identity, produced_root) not in produced_pairs
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                path,
                "reconciliation receipt does not join map and produced row",
            )
        expected_map_root = _identity_hash(
            {
                "schema": _FINAL_MAP_OCCURRENCE_SCHEMA,
                "address": address,
                "output_key_root": output_id,
                "final_version_root": commitment,
            }
        )
        if receipt["map_occurrence_root"] != expected_map_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                f"{path}.map_occurrence_root",
                "final map occurrence root does not independently recompute",
            )
        expected_receipt_root = _identity_hash(
            {
                "schema": _RECONCILIATION_RECEIPT_SCHEMA,
                "map_occurrence_root": expected_map_root,
                "produced_row_identity": row_identity,
                "produced_row_root": produced_root,
            }
        )
        receipt_root = _root(
            receipt["receipt_root"],
            path=f"{path}.receipt_root",
            code=TimelineOutputVerificationDisagreementCode.RECONCILIATION,
        )
        if receipt_root != expected_receipt_root:
            _fail(
                TimelineOutputVerificationDisagreementCode.RECONCILIATION,
                f"{path}.receipt_root",
                "reconciliation receipt root does not independently recompute",
            )
        receipt_roots.append(receipt_root)
        seen_ids.add(output_id)
    if seen_ids != set(placement_by_id):
        _fail(
            TimelineOutputVerificationDisagreementCode.RECONCILIATION,
            "account.reconciliation_receipts.receipts",
            "reconciliation receipts and final placements must be bijective",
        )
    expected_population_root = _identity_hash(
        {
            "schema": _RECONCILIATION_RECEIPT_SCHEMA + ".population",
            "receipt_roots": sorted(receipt_roots),
        }
    )
    if row["population_root"] != expected_population_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.RECONCILIATION,
            "account.reconciliation_receipts.population_root",
            "reconciliation population root does not independently recompute",
        )
    return len(receipts)


def _standalone_and_residuals(
    terminals_value: Primitive,
    residuals_value: Primitive,
    *,
    writer_receipts: tuple[dict[str, Primitive], ...],
) -> tuple[int, int]:
    terminals_row = _mapping(
        terminals_value,
        path="account.standalone_event_terminals",
        fields=frozenset({"schema", "terminals"}),
        code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )
    if terminals_row["schema"] != _STANDALONE_TERMINAL_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.standalone_event_terminals.schema",
            "standalone terminal schema is incorrect",
        )
    terminals = _list(
        terminals_row["terminals"],
        path="account.standalone_event_terminals.terminals",
        code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )
    _require_sorted(terminals, path="account.standalone_event_terminals.terminals")
    writer_population = {_canonical_bytes(receipt) for receipt in writer_receipts}
    diagnostics: list[Primitive] = []
    nested_writer_receipts: list[Primitive] = []
    closed_outcomes = {
        "StandaloneEventWriteBatch",
        "StandaloneEventNoWrite",
        "StandaloneEventWithheld",
        "StandaloneEventUnavailable",
        "StandaloneEventContradicted",
    }
    for index, terminal_value in enumerate(terminals):
        path = f"account.standalone_event_terminals.terminals[{index}]"
        terminal = _mapping(
            terminal_value,
            path=path,
            fields=frozenset({"planning_outcome", "transformation_receipts"}),
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
        outcome = _mapping(
            terminal["planning_outcome"],
            path=f"{path}.planning_outcome",
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
        if "variant" not in outcome or outcome["variant"] not in closed_outcomes:
            _fail(
                TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
                f"{path}.planning_outcome.variant",
                "standalone terminal variant is not closed",
            )
        if "request" not in outcome or "diagnostics" not in outcome:
            _fail(
                TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
                f"{path}.planning_outcome",
                "standalone terminal omits request or diagnostics",
            )
        _mapping(
            outcome["request"],
            path=f"{path}.planning_outcome.request",
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
        outcome_diagnostics = _list(
            outcome["diagnostics"],
            path=f"{path}.planning_outcome.diagnostics",
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
        _require_sorted(
            outcome_diagnostics,
            path=f"{path}.planning_outcome.diagnostics",
        )
        diagnostics.extend(outcome_diagnostics)
        nested = _list(
            terminal["transformation_receipts"],
            path=f"{path}.transformation_receipts",
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
        for receipt in nested:
            if _canonical_bytes(receipt) not in writer_population:
                _fail(
                    TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
                    f"{path}.transformation_receipts",
                    "standalone terminal names an unknown writer receipt",
                )
            nested_writer_receipts.append(receipt)
    residuals = _mapping(
        residuals_value,
        path="account.residual_commitments",
        fields=frozenset({"schema", "findings"}),
        code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )
    if residuals["schema"] != _RESIDUAL_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.residual_commitments.schema",
            "residual schema is incorrect",
        )
    findings = _list(
        residuals["findings"],
        path="account.residual_commitments.findings",
        code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
    )
    _require_sorted(findings, path="account.residual_commitments.findings")
    expected_findings = sorted(diagnostics, key=_canonical_bytes)
    if findings != expected_findings:
        _fail(
            TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
            "account.residual_commitments.findings",
            "residual findings do not conserve terminal diagnostics",
        )
    for index, finding_value in enumerate(findings):
        path = f"account.residual_commitments.findings[{index}]"
        finding = _mapping(
            finding_value,
            path=path,
            fields=frozenset(
                {
                    "kind",
                    "address",
                    "source_statute",
                    "witness_event_ids",
                    "witness_source_statutes",
                    "witness_execution_dates",
                    "semantic_detail",
                }
            ),
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
        _text(
            finding["kind"],
            path=f"{path}.kind",
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
        if finding["address"] is not None:
            _address(finding["address"], path=f"{path}.address")
        if finding["source_statute"] is not None:
            _text(
                finding["source_statute"],
                path=f"{path}.source_statute",
                code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
            )
        for field in (
            "witness_event_ids",
            "witness_source_statutes",
            "witness_execution_dates",
        ):
            values = _list(
                finding[field],
                path=f"{path}.{field}",
                code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
            )
            for value_index, item in enumerate(values):
                _text(
                    item,
                    path=f"{path}.{field}[{value_index}]",
                    code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
                )
        _mapping(
            finding["semantic_detail"],
            path=f"{path}.semantic_detail",
            code=TimelineOutputVerificationDisagreementCode.RESIDUAL_ACCOUNTING,
        )
    return len(terminals), len(findings)


def _coverage(
    value: Primitive,
    *,
    partition_counts: tuple[int, int, int, int, int],
    producer_terminal_count: int,
    zero_terminal_count: int,
    produced_count: int,
    placement_count: int,
    output_terminal_count: int,
    transformation_count: int,
    writer_receipt_count: int,
    reconciliation_count: int,
    standalone_count: int,
    residual_count: int,
) -> None:
    row = _mapping(
        value,
        path="account.coverage",
        fields=frozenset(
            {
                "schema",
                "declared_partition_counts",
                "declared_writable_producer_count",
                "producer_terminal_count",
                "zero_output_producer_terminal_count",
                "nonzero_output_producer_terminal_count",
                "produced_ledger_row_count",
                "final_map_occurrence_count",
                "output_occurrence_terminal_count",
                "transformation_count",
                "writer_receipt_count",
                "reconciliation_receipt_count",
                "standalone_event_terminal_count",
                "residual_finding_count",
            }
        ),
        code=TimelineOutputVerificationDisagreementCode.COVERAGE,
    )
    if row["schema"] != _COVERAGE_SCHEMA:
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "account.coverage.schema",
            "coverage schema is incorrect",
        )
    partition_row = _mapping(
        row["declared_partition_counts"],
        path="account.coverage.declared_partition_counts",
        fields=frozenset(_PARTITIONS),
        code=TimelineOutputVerificationDisagreementCode.COVERAGE,
    )
    (
        base_partition_count,
        operation_partition_count,
        temporal_event_partition_count,
        migration_partition_count,
        committed_contribution_partition_count,
    ) = partition_counts
    expected_partition: dict[str, Primitive] = {
        "base": base_partition_count,
        "operation": operation_partition_count,
        "temporal_event": temporal_event_partition_count,
        "migration": migration_partition_count,
        "committed_contribution": committed_contribution_partition_count,
    }
    if partition_row != expected_partition:
        _fail(
            TimelineOutputVerificationDisagreementCode.COVERAGE,
            "account.coverage.declared_partition_counts",
            "declared partition counts do not reconstruct",
        )
    writable_count = sum(partition_counts[:3])
    expected_counts = {
        "declared_writable_producer_count": writable_count,
        "producer_terminal_count": producer_terminal_count,
        "zero_output_producer_terminal_count": zero_terminal_count,
        "nonzero_output_producer_terminal_count": (
            producer_terminal_count - zero_terminal_count
        ),
        "produced_ledger_row_count": produced_count,
        "final_map_occurrence_count": placement_count,
        "output_occurrence_terminal_count": output_terminal_count,
        "transformation_count": transformation_count,
        "writer_receipt_count": writer_receipt_count,
        "reconciliation_receipt_count": reconciliation_count,
        "standalone_event_terminal_count": standalone_count,
        "residual_finding_count": residual_count,
    }
    for name, expected in expected_counts.items():
        observed = _integer(
            row[name],
            path=f"account.coverage.{name}",
            code=TimelineOutputVerificationDisagreementCode.COVERAGE,
        )
        if observed != expected:
            _fail(
                TimelineOutputVerificationDisagreementCode.COVERAGE,
                f"account.coverage.{name}",
                "coverage count does not independently reconstruct",
            )


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class _ExtractedProduct:
    serving_value_map_projection: bytes
    placement_relation_projection: bytes
    declared_population: bytes
    production_joins: bytes
    produced_outputs: bytes
    transformations: bytes
    writer_coordinate_receipts: bytes
    reconciliation_receipts: bytes
    standalone_event_terminals: bytes
    residual_commitments: bytes
    coverage: bytes
    account_preimage: bytes
    value_domain: str
    value_schema: str
    value_profile: str
    value_preimage: bytes
    value_root: str
    occurrence_domain: str
    occurrence_schema: str
    occurrence_profile: str
    occurrence_preimage: bytes
    occurrence_root: str
    account_domain: str
    account_schema: str
    account_profile: str
    inventory_account_preimage: bytes
    account_root: str


def _extract_product(
    product: TimelineFrozenOutputProductPrimitiveSource,
) -> _ExtractedProduct:
    serving_value_map_projection = product.serving_value_map_projection
    placement_relation_projection = product.placement_relation_projection
    account = product.output_account
    inventory = product.root_inventory

    declared_population = account.declared_population
    production_joins = account.production_joins
    produced_outputs = account.produced_outputs
    transformations = account.transformations
    writer_coordinate_receipts = account.writer_coordinate_receipts
    reconciliation_receipts = account.reconciliation_receipts
    standalone_event_terminals = account.standalone_event_terminals
    residual_commitments = account.residual_commitments
    coverage = account.coverage
    account_preimage = account.canonical_preimage

    value_entry = inventory.value_map
    occurrence_entry = inventory.occurrence_mapping
    account_entry = inventory.output_account

    value_domain = value_entry.domain.value
    value_schema = value_entry.schema
    value_profile = value_entry.profile
    value_preimage = value_entry.canonical_preimage
    value_root = value_entry.baseline_root
    occurrence_domain = occurrence_entry.domain.value
    occurrence_schema = occurrence_entry.schema
    occurrence_profile = occurrence_entry.profile
    occurrence_preimage = occurrence_entry.canonical_preimage
    occurrence_root = occurrence_entry.baseline_root
    account_domain = account_entry.domain.value
    account_schema = account_entry.schema
    account_profile = account_entry.profile
    inventory_account_preimage = account_entry.canonical_preimage
    account_root = account_entry.baseline_root

    for path, value in (
        ("product.serving_value_map_projection", serving_value_map_projection),
        ("product.placement_relation_projection", placement_relation_projection),
        ("account.declared_population", declared_population),
        ("account.production_joins", production_joins),
        ("account.produced_outputs", produced_outputs),
        ("account.transformations", transformations),
        ("account.writer_coordinate_receipts", writer_coordinate_receipts),
        ("account.reconciliation_receipts", reconciliation_receipts),
        ("account.standalone_event_terminals", standalone_event_terminals),
        ("account.residual_commitments", residual_commitments),
        ("account.coverage", coverage),
        ("account.canonical_preimage", account_preimage),
        ("inventory.value_map.canonical_preimage", value_preimage),
        (
            "inventory.occurrence_mapping.canonical_preimage",
            occurrence_preimage,
        ),
        (
            "inventory.output_account.canonical_preimage",
            inventory_account_preimage,
        ),
    ):
        if type(value) is not bytes:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                path,
                "frozen primitive must be exact bytes",
            )
    for path, value in (
        ("inventory.value_map.domain", value_domain),
        ("inventory.value_map.schema", value_schema),
        ("inventory.value_map.profile", value_profile),
        ("inventory.occurrence_mapping.domain", occurrence_domain),
        ("inventory.occurrence_mapping.schema", occurrence_schema),
        ("inventory.occurrence_mapping.profile", occurrence_profile),
        ("inventory.output_account.domain", account_domain),
        ("inventory.output_account.schema", account_schema),
        ("inventory.output_account.profile", account_profile),
        ("inventory.value_map.baseline_root", value_root),
        (
            "inventory.occurrence_mapping.baseline_root",
            occurrence_root,
        ),
        ("inventory.output_account.baseline_root", account_root),
    ):
        if type(value) is not str:
            _fail(
                TimelineOutputVerificationDisagreementCode.PRIMITIVE_SPECIES,
                path,
                "inventory identity must be an exact string",
            )
    return _ExtractedProduct(
        serving_value_map_projection=serving_value_map_projection,
        placement_relation_projection=placement_relation_projection,
        declared_population=declared_population,
        production_joins=production_joins,
        produced_outputs=produced_outputs,
        transformations=transformations,
        writer_coordinate_receipts=writer_coordinate_receipts,
        reconciliation_receipts=reconciliation_receipts,
        standalone_event_terminals=standalone_event_terminals,
        residual_commitments=residual_commitments,
        coverage=coverage,
        account_preimage=account_preimage,
        value_domain=value_domain,
        value_schema=value_schema,
        value_profile=value_profile,
        value_preimage=value_preimage,
        value_root=value_root,
        occurrence_domain=occurrence_domain,
        occurrence_schema=occurrence_schema,
        occurrence_profile=occurrence_profile,
        occurrence_preimage=occurrence_preimage,
        occurrence_root=occurrence_root,
        account_domain=account_domain,
        account_schema=account_schema,
        account_profile=account_profile,
        inventory_account_preimage=inventory_account_preimage,
        account_root=account_root,
    )


def _verify(product: _ExtractedProduct) -> TimelineOutputVerificationAgreement:
    expected_inventory = (
        (
            product.value_domain,
            product.value_schema,
            product.value_profile,
            "value_map",
            _VALUE_MAP_SCHEMA,
            _VALUE_MAP_PROFILE,
        ),
        (
            product.occurrence_domain,
            product.occurrence_schema,
            product.occurrence_profile,
            "occurrence_mapping",
            _OCCURRENCE_MAPPING_SCHEMA,
            _OCCURRENCE_MAPPING_PROFILE,
        ),
        (
            product.account_domain,
            product.account_schema,
            product.account_profile,
            "output_account",
            _OUTPUT_ACCOUNT_SCHEMA,
            _OUTPUT_ACCOUNT_PROFILE,
        ),
    )
    for domain, schema, profile, expected_domain, expected_schema, expected_profile in (
        expected_inventory
    ):
        if (
            domain != expected_domain
            or schema != expected_schema
            or profile != expected_profile
        ):
            _fail(
                TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
                f"root_inventory.{expected_domain}",
                "root inventory domain, schema, or profile is incorrect",
            )
    serving = _decode(
        product.serving_value_map_projection,
        path="serving_value_map_projection",
    )
    value_preimage = _decode(product.value_preimage, path="root_inventory.value_map")
    occurrence_preimage = _decode(
        product.occurrence_preimage,
        path="root_inventory.occurrence_mapping",
    )
    account_preimage = _decode(
        product.inventory_account_preimage,
        path="root_inventory.output_account",
    )
    if product.placement_relation_projection != product.occurrence_preimage:
        _fail(
            TimelineOutputVerificationDisagreementCode.FROZEN_SECTION,
            "placement_relation_projection",
            "placement projection is not the occurrence root preimage",
        )
    if product.account_preimage != product.inventory_account_preimage:
        _fail(
            TimelineOutputVerificationDisagreementCode.FROZEN_SECTION,
            "output_account.canonical_preimage",
            "account section and root-inventory preimage differ",
        )
    value_mapping = _mapping(value_preimage, path="root_inventory.value_map")
    occurrence_mapping = _mapping(
        occurrence_preimage,
        path="root_inventory.occurrence_mapping",
    )
    account_mapping = _mapping(
        account_preimage,
        path="root_inventory.output_account",
        fields=frozenset(
            {
                "schema",
                "profile",
                "value_map_root",
                "occurrence_mapping_root",
                "declared_population",
                "production_joins",
                "produced_outputs",
                "transformations",
                "writer_coordinate_receipts",
                "reconciliation_receipts",
                "standalone_event_terminals",
                "residual_commitments",
                "coverage",
            }
        ),
    )
    if (
        value_mapping["schema"] != _VALUE_MAP_SCHEMA
        or value_mapping["profile"] != _VALUE_MAP_PROFILE
        or occurrence_mapping["schema"] != _OCCURRENCE_MAPPING_SCHEMA
        or occurrence_mapping["profile"] != _OCCURRENCE_MAPPING_PROFILE
        or account_mapping["schema"] != _OUTPUT_ACCOUNT_SCHEMA
        or account_mapping["profile"] != _OUTPUT_ACCOUNT_PROFILE
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.SCHEMA_PROFILE,
            "root_inventory",
            "root preimage schema/profile identity is incorrect",
        )
    expected_value_root = _identity_hash(value_preimage)
    expected_occurrence_root = _identity_hash(occurrence_preimage)
    if product.value_root != expected_value_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.value_map.baseline_root",
            "value-map root does not independently recompute",
        )
    if product.occurrence_root != expected_occurrence_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.occurrence_mapping.baseline_root",
            "occurrence-mapping root does not independently recompute",
        )
    if (
        account_mapping["value_map_root"] != expected_value_root
        or account_mapping["occurrence_mapping_root"] != expected_occurrence_root
    ):
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.output_account",
            "output account does not commit the preceding two roots",
        )
    section_bytes = (
        ("declared_population", product.declared_population),
        ("production_joins", product.production_joins),
        ("produced_outputs", product.produced_outputs),
        ("transformations", product.transformations),
        ("writer_coordinate_receipts", product.writer_coordinate_receipts),
        ("reconciliation_receipts", product.reconciliation_receipts),
        ("standalone_event_terminals", product.standalone_event_terminals),
        ("residual_commitments", product.residual_commitments),
        ("coverage", product.coverage),
    )
    decoded_sections: dict[str, Primitive] = {}
    for name, preimage in section_bytes:
        section = _decode(preimage, path=f"output_account.{name}")
        if section != account_mapping[name]:
            _fail(
                TimelineOutputVerificationDisagreementCode.FROZEN_SECTION,
                f"output_account.{name}",
                "frozen section differs from the account preimage",
            )
        decoded_sections[name] = section
    placements, _placement_values = _serving_and_placements(
        serving,
        value_preimage,
        occurrence_preimage,
    )
    producers, partition_counts = _declared_population(
        decoded_sections["declared_population"]
    )
    produced, terminal_values = _produced_outputs(
        decoded_sections["produced_outputs"],
        producers=producers,
    )
    production_join_verification = _production_joins(
        decoded_sections["production_joins"],
        producers=producers,
        produced=produced,
    )
    producer_terminal_count = production_join_verification.producer_terminal_count
    zero_terminal_count = (
        production_join_verification.zero_output_producer_terminal_count
    )
    transformations, writer_receipts = _transformations_and_receipts(
        decoded_sections["transformations"],
        decoded_sections["writer_coordinate_receipts"],
    )
    _terminal_dispositions(
        terminal_values,
        produced=produced,
        placements=placements,
        transformations=transformations,
    )
    reconciliation_count = _reconciliation(
        decoded_sections["reconciliation_receipts"],
        placements=placements,
        produced=produced,
    )
    standalone_count, residual_count = _standalone_and_residuals(
        decoded_sections["standalone_event_terminals"],
        decoded_sections["residual_commitments"],
        writer_receipts=writer_receipts,
    )
    _coverage(
        decoded_sections["coverage"],
        partition_counts=partition_counts,
        producer_terminal_count=producer_terminal_count,
        zero_terminal_count=zero_terminal_count,
        produced_count=len(produced),
        placement_count=len(placements),
        output_terminal_count=len(terminal_values),
        transformation_count=len(transformations),
        writer_receipt_count=len(writer_receipts),
        reconciliation_count=reconciliation_count,
        standalone_count=standalone_count,
        residual_count=residual_count,
    )
    expected_account_root = _identity_hash(account_preimage)
    if product.account_root != expected_account_root:
        _fail(
            TimelineOutputVerificationDisagreementCode.ROOT_MISMATCH,
            "root_inventory.output_account.baseline_root",
            "output-account root does not independently recompute",
        )
    return TimelineOutputVerificationAgreement(
        verifier_id=TIMELINE_FROZEN_OUTPUT_VERIFIER_ID,
        boundary=TIMELINE_FROZEN_OUTPUT_VERIFIER_BOUNDARY,
        value_map_root=expected_value_root,
        occurrence_mapping_root=expected_occurrence_root,
        output_account_root=expected_account_root,
        declared_partition_counts=partition_counts,
        producer_terminal_count=producer_terminal_count,
        zero_output_producer_terminal_count=zero_terminal_count,
        produced_occurrence_count=len(produced),
        final_placement_count=len(placements),
        transformation_count=len(transformations),
        residual_finding_count=residual_count,
    )


def verify_timeline_frozen_output(
    product: TimelineFrozenOutputProductPrimitiveSource,
) -> TimelineOutputVerificationResult:
    """Independently verify one frozen product without producer callbacks.

    The single-argument boundary deliberately exposes no private callback,
    codec, or hash override.  Extraction reads each canonical-byte field and
    scalar inventory identity once, then discards all carrier references.  The
    only caught failure is the verifier's own named disagreement signal;
    unexpected implementation errors remain loud.
    """

    try:
        extracted = _extract_product(product)
        return _verify(extracted)
    except _VerificationFailure as failure:
        return TimelineOutputVerificationDisagreement(
            code=failure.code,
            path=failure.path,
            detail=failure.detail,
        )
