"""Shared projection from replay adjudications to corpus evidence rows."""
import hashlib
from lawvm.substrate.canonical_json import JsonValue
import json
from dataclasses import dataclass
from enum import Enum
from typing import overload, cast
from collections.abc import Iterable, Mapping

from lawvm.core.diagnostic_records import (
    BLOCKING_STRICT_DISPOSITIONS,
    DIAGNOSTIC_DETAIL_ENVELOPE_KEYS,
    diagnostic_detail,
)
from lawvm.core.evidence_contracts import CorpusFindingEvidenceRow
from lawvm.core.frozen_values import FrozenDiagnosticValue, require_frozen_diagnostic_mapping
from lawvm.core.quirks_disposition import QuirksDisposition, coerce_quirks_disposition
from lawvm.core.typed_carrier_protocols import (
    CompileAdjudicationProtocol,
    coerce_adjudication,
)
from lawvm.core.projection_rows import (
    require_mapping_string,
    require_string_key_mapping,
)

ADJUDICATION_DETAIL_RULE_ID = "adjudication_evidence.typed_detail_mapping"
ADJUDICATION_FINDING_ID_RULE_ID = "adjudication_evidence.finding_identity"


def text_or_none(value: JsonValue | None) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if text else None


def _mapping_text(row: Mapping[str, JsonValue], field_name: str) -> str | None:
    """Read a legacy mapping text field without stringifying malformed evidence."""

    value = require_mapping_string(
        row.get(field_name),
        owner="AdjudicationEvidence",
        field_name=field_name,
        required=False,
    )
    return value or None


@dataclass(frozen=True, slots=True, match_args=False)
class AdjudicationEvidenceInput:
    kind: str
    detail: Mapping[str, JsonValue]
    blocking: bool
    phase: str
    op_id: str = ""
    source_statute: str = ""
    message: str = ""


def _require_blocking(adjudication: CompileAdjudicationProtocol | Mapping[str, JsonValue], raw_blocking: JsonValue | None, *, kind: str) -> bool:
    if not isinstance(raw_blocking, bool):
        raise TypeError(
            "adjudication carrier must supply a typed bool 'blocking'; "
            f"got {type(raw_blocking)!r} for kind={kind!r}. The emitter must "
            "classify the finding instead of relying on a permissive default."
        )
    return raw_blocking


def _require_phase(raw_phase: JsonValue | None, *, kind: str) -> str:
    phase = text_or_none(raw_phase)
    if phase is None:
        raise ValueError(
            "adjudication carrier must supply a non-empty 'phase' set by the "
            f"emitter; got {raw_phase!r} for kind={kind!r}. Phase ownership "
            "cannot be guessed from the kind string."
        )
    return phase


@overload
def _adjudication_input(
    adjudication: Mapping[str, JsonValue],
    *,
    default_kind: str,
) -> AdjudicationEvidenceInput: ...


@overload
def _adjudication_input(
    adjudication: CompileAdjudicationProtocol,
    *,
    default_kind: str,
) -> AdjudicationEvidenceInput: ...


def _adjudication_input(
    adjudication: CompileAdjudicationProtocol | Mapping[str, JsonValue],
    *,
    default_kind: str,
) -> AdjudicationEvidenceInput:
    coerce_adjudication(adjudication)
    if isinstance(adjudication, Mapping):
        # ``@overload`` pair above gives ty the explicit case split for the
        # ``Mapping`` vs typed-instance branches at the function boundary; the
        # local helper ``_mapping_view`` below isolates the one residual
        # ``cast`` workaround for the ``Protocol | Mapping[str, JsonValue]`` union
        # narrowing quirk documented in ``typed_carrier_protocols`` (after a
        # bare ``isinstance(.., Mapping)`` narrowing, ty emits a spurious
        # ``Never`` overload variant on ``Mapping.get`` because the Protocol
        # branch narrows to ``CompileAdjudicationProtocol & Top[Mapping]``,
        # whose data attributes like ``kind: str`` shadow the ``Mapping.get``
        # resolution). Runtime behaviour is unchanged: ``isinstance`` is the
        # runtime guard; the cast is the ty-only narrowing hint.
        mapping_view = _mapping_view(adjudication)
        raw_kind = _mapping_text(mapping_view, "kind")
        raw_detail = mapping_view["detail"] if "detail" in mapping_view else {}
        raw_op_id = _mapping_text(mapping_view, "op_id")
        raw_source_statute = _mapping_text(mapping_view, "source_statute")
        raw_message = _mapping_text(mapping_view, "message")
        raw_blocking = mapping_view.get("blocking")
        raw_phase = _mapping_text(mapping_view, "phase")
    else:
        raw_kind = adjudication.kind
        raw_detail = adjudication.detail
        raw_op_id = adjudication.op_id
        raw_source_statute = adjudication.source_statute
        raw_message = adjudication.message
        raw_blocking = adjudication.blocking
        raw_phase = adjudication.phase
    kind = text_or_none(raw_kind) or default_kind
    return AdjudicationEvidenceInput(
        kind=kind,
        detail=_mapping_or_empty(raw_detail),
        blocking=_require_blocking(adjudication, raw_blocking, kind=kind),
        phase=_require_phase(raw_phase, kind=kind),
        op_id=text_or_none(raw_op_id) or "",
        source_statute=text_or_none(raw_source_statute) or "",
        message=text_or_none(raw_message) or "",
    )


@overload
def _adjudication_kind(
    adjudication: Mapping[str, JsonValue],
    *,
    default_kind: str,
) -> str: ...


@overload
def _adjudication_kind(
    adjudication: CompileAdjudicationProtocol,
    *,
    default_kind: str,
) -> str: ...


def _adjudication_kind(
    adjudication: CompileAdjudicationProtocol | Mapping[str, JsonValue],
    *,
    default_kind: str,
) -> str:
    coerce_adjudication(adjudication)
    if isinstance(adjudication, Mapping):
        # See ``_adjudication_input`` for the ``@overload``-vs-``cast`` note;
        # the ``_mapping_view`` helper centralizes the residual cast for the
        # union narrowing quirk documented in ``typed_carrier_protocols``.
        mapping_view = _mapping_view(adjudication)
        raw_kind = _mapping_text(mapping_view, "kind")
    else:
        raw_kind = adjudication.kind
    return text_or_none(raw_kind) or default_kind


def _mapping_view(
    adjudication: CompileAdjudicationProtocol | Mapping[str, JsonValue],
) -> Mapping[str, JsonValue]:
    """Isolate the ``cast(Mapping[str, JsonValue], adjudication)`` workaround.

    Per DEFERRED_ROADMAP.md D4: ty emits a spurious ``Never`` overload variant
    on ``Mapping.get`` resolution after a bare ``isinstance(.., Mapping)``
    narrowing of ``CompileAdjudicationProtocol | Mapping[str, JsonValue]`` — the
    union narrows to ``CompileAdjudicationProtocol & Top[Mapping]`` whose
    data attributes (``kind: str`` etc. from the Protocol) shadow ``Mapping.get``
    resolution (see the module docstring of ``typed_carrier_protocols`` for
    the longer note). The cleanest local fix is the typed local-variable
    annotation ``mapping_view: Mapping[str, JsonValue] = adjudication``; however, ty
    rejects that annotation for the same intersection reason. The remaining
    options were ``typing.overload`` at the function boundary (declared above
    on both ``_adjudication_input`` and ``_adjudication_kind`` for call-site
    clarity — they do NOT resolve the in-body narrowing) and isolating the
    residual ``cast`` in this one helper (this function) so the workaround is
    visible at a single site rather than duplicated across both callers
    (DEFERRED_ROADMAP.md D4 option (c)). Runtime behaviour: ``isinstance`` is
    the runtime guard (assertion mirrors the prior ``if`` branch); ``cast`` is
    a ty-only narrowing hint that returns the same object at runtime.

    The reciprocal options that would eliminate the ``cast`` entirely
    (option (b): make typed carriers explicitly inherit the Protocol under
    ``TYPE_CHECKING``) touch >2 source files beyond ``adjudication_evidence.py``
    and are deferred per the D4 STOP-and-report guard.
    """
    if not isinstance(adjudication, Mapping):
        raise TypeError("_require_mapping_adjudication expects a mapping adjudication")
    return cast(Mapping[str, JsonValue], adjudication)


def adjudication_kind_counts(adjudications: Iterable[CompileAdjudicationProtocol | Mapping[str, JsonValue]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for adjudication in adjudications:
        kind = _adjudication_kind(adjudication, default_kind="unknown")
        counts[kind] = (counts[kind] if kind in counts else 0) + 1
    return dict(sorted(counts.items()))


def _mapping_or_empty(value: JsonValue | None) -> Mapping[str, JsonValue]:
    return require_string_key_mapping(
        value,
        owner="AdjudicationEvidence",
        field_name="detail",
        rule_id=ADJUDICATION_DETAIL_RULE_ID,
    )


def _resolve_disposition(
    *, blocking: bool, kind: str, raw_strict: str | None
) -> str:
    """Resolve the strict disposition, failing loud on a blocking finding.

    A blocking finding must carry a blocking strict disposition. We never
    silently downgrade it to ``record`` or fabricate ``block`` over a
    non-blocking disposition the emitter explicitly supplied.
    """

    if raw_strict is None:
        return "block" if blocking else "record"
    if blocking and raw_strict not in BLOCKING_STRICT_DISPOSITIONS:
        raise ValueError(
            f"blocking adjudication kind={kind!r} has non-blocking "
            f"strict_disposition={raw_strict!r}; a blocking finding must carry "
            "a blocking disposition."
        )
    return raw_strict


def _build_diagnostic_detail(
    *,
    kind: str,
    blocking: bool,
    phase: str,
    detail: Mapping[str, JsonValue],
) -> Mapping[str, JsonValue]:
    raw_strict = _mapping_text(detail, "strict_disposition")
    strict_disposition = _resolve_disposition(
        blocking=blocking, kind=kind, raw_strict=raw_strict
    )
    local_detail = {
        str(key): value
        for key, value in detail.items()
        if str(key) not in DIAGNOSTIC_DETAIL_ENVELOPE_KEYS
    }
    return diagnostic_detail(
        rule_id=_mapping_text(detail, "rule_id") or kind,
        phase=phase,
        blocking=blocking,
        family=_mapping_text(detail, "family") or "",
        reason=_mapping_text(detail, "reason") or "",
        message=_mapping_text(detail, "message") or "",
        strict_disposition=strict_disposition,
        quirks_disposition=coerce_quirks_disposition(
            _mapping_text(detail, "quirks_disposition") or QuirksDisposition.RECORD
        ),
        detail=local_detail,
    )


def _canonical_identity_value(value: JsonValue, *, path: str) -> JsonValue:
    """Convert detail payload values to a deterministic identity shape.

    Finding identity cannot depend on mapping insertion order or collection
    position.  The detail carrier is an evidence-plane boundary, so unsupported
    values fail loudly instead of being stringified into an unstable object
    representation (or falling back to an ordinal).
    """

    if isinstance(value, Enum):
        # Enum carriers are typed semantic values, but their stable identity
        # is the value that crosses the evidence/projection boundary. Recurse
        # so non-scalar enum values remain subject to the same strict shape
        # checks as ordinary detail values.
        return _canonical_identity_value(value.value, path=f"{path}.value")
    if value is None or type(value) in (str, int, float, bool):
        return value
    if isinstance(value, Mapping):
        entries: list[tuple[str, JsonValue]] = []
        for key, inner in value.items():
            if not isinstance(key, str):
                raise TypeError(
                    f"{ADJUDICATION_FINDING_ID_RULE_ID}: non-string detail key at {path}"
                )
            entries.append(
                (key, _canonical_identity_value(inner, path=f"{path}.{key}"))
            )
        return {key: inner for key, inner in sorted(entries)}
    if isinstance(value, (list, tuple)):
        return [
            _canonical_identity_value(inner, path=f"{path}[{index}]")
            for index, inner in enumerate(value)
        ]
    if isinstance(value, (set, frozenset)):
        normalized = [
            _canonical_identity_value(inner, path=f"{path}[]") for inner in value
        ]
        return sorted(
            normalized,
            key=lambda item: json.dumps(
                item, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ),
        )
    raise TypeError(
        f"{ADJUDICATION_FINDING_ID_RULE_ID}: unsupported detail value at {path}: "
        f"{type(value).__name__}"
    )


def _canonical_wire_detail(value: JsonValue, *, path: str) -> JsonValue:
    """Project diagnostic detail into the exact evidence-row wire shape.

    Adjudication identity deliberately admits immutable unordered detail
    values (``set``/``frozenset``) so an op-less finding cannot acquire a
    positional identity.  The shared wire encoder intentionally rejects sets,
    so the evidence adapter must make that semantic projection explicit before
    constructing a ``CorpusFindingEvidenceRow``.  Reuse the same canonical
    recipe as identity; this is a projection only and does not authorize
    replay.
    """

    return _canonical_identity_value(value, path=path)


def _adjudication_identity_digest(record: AdjudicationEvidenceInput) -> str:
    """Return the stable semantic discriminator for an op-less finding."""

    identity = {
        "kind": record.kind,
        "message": record.message,
        "source_statute": record.source_statute,
        "blocking": record.blocking,
        "phase": record.phase,
        "detail": _canonical_identity_value(record.detail, path="detail"),
    }
    encoded = json.dumps(
        identity,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:20]


def adjudication_record_diagnostic_detail(
    record: Mapping[str, JsonValue],
) -> dict[str, FrozenDiagnosticValue]:
    """Build the shared diagnostic envelope for a replay adjudication record.

    This is a projection adapter only. It does not replace frontend-local
    adjudication carriers or classify their extra detail payloads.

    ``blocking`` and ``phase`` are read from the carrier (top-level keys), not
    inferred from ``detail`` with a permissive default nor guessed from the
    kind string. Both are required: the emitter owns enforcement significance
    and phase provenance.
    """

    kind = _mapping_text(record, "kind") or "compile_adjudication"
    detail = _mapping_or_empty(record["detail"] if "detail" in record else {})
    blocking = _require_blocking(record, record.get("blocking"), kind=kind)
    phase = _require_phase(record.get("phase"), kind=kind)
    return cast(
        dict[str, FrozenDiagnosticValue],
        _build_diagnostic_detail(
            kind=kind, blocking=blocking, phase=phase, detail=detail
        ),
    )


def adjudication_diagnostic_detail(
    adjudication: CompileAdjudicationProtocol | Mapping[str, JsonValue],
) -> dict[str, FrozenDiagnosticValue]:
    """Build the shared diagnostic envelope for a CompileAdjudication-like object."""

    record = _adjudication_input(adjudication, default_kind="compile_adjudication")
    return cast(
        dict[str, FrozenDiagnosticValue],
        _build_diagnostic_detail(
            kind=record.kind,
            blocking=record.blocking,
            phase=record.phase,
            detail=record.detail,
        ),
    )


def _adjudication_finding_id(
    *,
    frontend_id: str,
    base_id: str,
    as_of: str,
    record: AdjudicationEvidenceInput,
) -> str:
    identity_digest = _adjudication_identity_digest(record)
    # An operation may emit multiple distinct findings (for example, one
    # recovery observation per physical carrier) while retaining its stable
    # descriptive ``op_id``.  The op id is therefore a subject component, not
    # a complete finding identity.  Keep the semantic digest beside it so
    # those findings remain separately addressable; genuinely repeated,
    # byte-for-byte-equivalent records still collide and fail loudly below.
    suffix = (
        f"{record.op_id}:{identity_digest}"
        if record.op_id
        else f"adjudication-{identity_digest}"
    )
    return f"{frontend_id}:{base_id}:{as_of}:{record.kind}:{suffix}"


def adjudication_finding_evidence_rows(
    adjudications: Iterable[CompileAdjudicationProtocol | Mapping[str, JsonValue]],
    *,
    frontend_id: str,
    base_id: str,
    as_of: str,
) -> tuple[CorpusFindingEvidenceRow, ...]:
    """Project replay compile adjudications into shared corpus finding rows."""

    rows: list[CorpusFindingEvidenceRow] = []
    finding_ids: set[str] = set()
    for adjudication in adjudications:
        record = _adjudication_input(adjudication, default_kind="compile_adjudication")
        detail = _build_diagnostic_detail(
            kind=record.kind,
            blocking=record.blocking,
            phase=record.phase,
            detail=record.detail,
        )
        source_statute = record.source_statute or base_id
        finding_id = _adjudication_finding_id(
            frontend_id=frontend_id,
            base_id=base_id,
            as_of=as_of,
            record=record,
        )
        if finding_id in finding_ids:
            raise ValueError(
                "adjudication evidence rows must have unique finding_id values: "
                f"{finding_id}; rule_id={ADJUDICATION_FINDING_ID_RULE_ID}"
            )
        finding_ids.add(finding_id)
        wire_detail = _canonical_wire_detail(record.detail, path="detail")
        wire_diagnostic_detail = _canonical_wire_detail(
            detail, path="diagnostic_detail"
        )
        if not isinstance(wire_detail, dict) or not isinstance(
            wire_diagnostic_detail, dict
        ):
            raise TypeError(
                f"{ADJUDICATION_FINDING_ID_RULE_ID}: detail projections must be mappings"
            )
        rows.append(
            CorpusFindingEvidenceRow(
                finding_id=finding_id,
                frontend_id=frontend_id,
                family=record.kind,
                rule_id=str(detail["rule_id"]),
                phase=str(detail["phase"]),
                message=record.message or record.kind,
                source_artifact_id=source_statute,
                source_unit_id=record.op_id,
                related_row_ids=(record.op_id,) if record.op_id else (),
                blocking=bool(detail["blocking"]),
                strict_disposition=str(detail["strict_disposition"]),
                quirks_disposition=coerce_quirks_disposition(detail["quirks_disposition"]),
                evidence=require_frozen_diagnostic_mapping(
                    {
                        "base_id": base_id,
                        "as_of": as_of,
                        "kind": record.kind,
                        "op_id": record.op_id,
                        "detail": wire_detail,
                        "diagnostic_detail": wire_diagnostic_detail,
                    },
                    path="CorpusFindingEvidenceRow.evidence",
                ),
            )
        )
    return tuple(rows)
