"""Admit an HTTP legal read only from the selected-legal-state cut.

A positive body is the cut owner's ``MaterializationCompleted`` value after
``check_selected_legal_state`` returns no disagreements. Anything else is that
owner's withheld or unavailable carrier. This module does not materialize a
PIT, read official source as the answer, or mint a second cut.
"""

import hashlib
from collections.abc import Mapping
from typing import Literal

from lawvm.core.address_closed_legal_state import LegalStateScope
from lawvm.core.akn_projection import (
    AKN_NS,
    LAWVM_AKN_NS,
    AknDiagnosticMode,
    AknDocumentMetadata,
    AknLifecycleEvent,
    AknProjectionDiagnostic,
    AknProjectionResult,
    ProjectionKind,
    ProjectionQueryType,
    project_akn_statute,
)
from lawvm.core.certificate_hashing import leaf_hash
from lawvm.core.ir import IRStatute
from lawvm.core.projection_loss import (
    ReversibilityClass,
    mint_projection_loss_receipt,
)
from lawvm.core.selected_legal_state_cut import (
    BaseOriginUnavailable,
    HistoryNotCompiled,
    MaterializationCompleted,
    MaterializationUnavailable,
    MaterializationWithheld,
    SelectedLegalStateOutcome,
    SelectedLegalStatePrerequisite,
    SelectedLegalStateRequest,
    check_selected_legal_state,
    compute_selected_legal_state,
)
from lawvm.substrate.canonical_json import JsonValue

_UNSEEN_BASE_DOMAIN = "lawvm.api.selected-legal-read.base-unavailable.v1"
_WITHHELD_SOURCE = "selected_legal_state_unavailable"
_ADMITTED_SOURCE = "selected_legal_state"
_STATE_SUMMARY_LIMIT = 400


def _is_iso_date(value: str) -> bool:
    from lawvm.api.domain import _is_iso_date as _domain_is_iso_date

    return _domain_is_iso_date(value)


def _unseen_request(work_id: str, instant: str) -> SelectedLegalStateRequest:
    """The premises this service actually has: no checked base, no compiled history."""

    return SelectedLegalStateRequest(
        work_id=work_id,
        instant=instant,
        scope=LegalStateScope.FULL_WORK,
        base=BaseOriginUnavailable(
            evidence_root=leaf_hash(
                _UNSEEN_BASE_DOMAIN,
                {
                    "reason": "public_service_has_no_checked_base_origin",
                    "work_id": work_id,
                },
            )
        ),
        history=HistoryNotCompiled(),
    )


def _unavailable() -> MaterializationUnavailable:
    return MaterializationUnavailable(
        prerequisites=(SelectedLegalStatePrerequisite.HISTORY_NOT_COMPILED,),
        cut=None,
    )


def resolve_selected_legal_read(
    *,
    work_id: str,
    instant: str | None,
    query_type: str = "governing",
    territory: str | None = None,
    request: SelectedLegalStateRequest | None = None,
) -> SelectedLegalStateOutcome:
    """Return the cut outcome for this query, or the owner's unavailable carrier.

    A supplied request is used only when it is the same work and instant. The
    public service has no checked base and no verified history, so that path
    asks the owner with those premises and does not invent a value.
    """

    if type(work_id) is not str or not work_id.strip():
        return _unavailable()
    if query_type != "governing" or territory is not None:
        # The existing cut answers one governing full-work query. A different
        # selector is not that query.
        return _unavailable()
    if request is not None:
        if (
            type(request) is not SelectedLegalStateRequest
            or request.work_id != work_id
            or instant is None
            or request.instant != instant
        ):
            return _unavailable()
        asked = request
    elif instant is None or not _is_iso_date(instant):
        return _unavailable()
    else:
        asked = _unseen_request(work_id, instant)
    outcome = compute_selected_legal_state(asked)
    if check_selected_legal_state(asked, outcome):
        if type(outcome) is MaterializationCompleted:
            return MaterializationWithheld(cut=outcome.cut, relations=outcome.relations)
        if type(outcome) is MaterializationUnavailable or type(outcome) is MaterializationWithheld:
            return outcome
        return _unavailable()
    return outcome


def read_is_admitted(outcome: SelectedLegalStateOutcome) -> bool:
    return type(outcome) is MaterializationCompleted


def state_payload_for_outcome(
    outcome: SelectedLegalStateOutcome,
    *,
    statute_id: str,
    jurisdiction: str,
    provision: str,
    as_of: str,
    query_type: str,
    territory: str | None,
    rendered: str = "",
    provision_found: bool = True,
    admitted_ir: Mapping[str, object] | None = None,
    include_ir: bool = False,
) -> dict[str, object]:
    """Seam payload. Positive text exists only on an admitted completed value."""

    admitted = type(outcome) is MaterializationCompleted
    text = (
        rendered
        if admitted and provision_found and type(rendered) is str
        else ""
    )
    query = {
        "statute_id": statute_id,
        "provision": provision,
        "as_of": as_of,
        "query_type": query_type,
        "territory": territory,
    }
    if admitted:
        provision_status = (
            "selected" if provision_found else "address_not_found"
        )
        payload: dict[str, object] = {
            "schema": "lawvm.provision_state.v1",
            "spec_version": "0.4",
            "jurisdiction": jurisdiction,
            "statute_id": statute_id,
            "provision_status": provision_status,
            "query": query,
            "text": {"rendered": text, "available": bool(text)},
            "hashes": {
                "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest() if text else "",
                "structured_content_hash": "",
                "derived_state_hash": "",
            },
            "admitted_value_root": outcome.value.value_root,
        }
        if text and include_ir and admitted_ir is not None:
            payload["ir"] = admitted_ir
        return payload
    status = "withheld" if type(outcome) is MaterializationWithheld else "unavailable"
    payload = {
        "schema": "lawvm.provision_state.v1",
        "spec_version": "0.4",
        "jurisdiction": jurisdiction,
        "statute_id": statute_id,
        "provision_status": status,
        "query": query,
        "version": None,
        "text": {"rendered": "", "available": False},
        "hashes": {
            "content_hash": "",
            "structured_content_hash": "",
            "derived_state_hash": "",
        },
        "selection": {"selection_status": status},
    }
    return payload


def empty_legal_tree() -> dict[str, object]:
    return {"kind": "body", "label": None, "text": "", "children": []}


def legal_source(admitted: bool) -> str:
    return _ADMITTED_SOURCE if admitted else _WITHHELD_SOURCE


def summary_text_projection(
    text: Mapping[str, object],
    *,
    admitted_value_root: object,
) -> dict[str, JsonValue]:
    """Summary text. Truncation is returned only with a receipt for that value.

    A withheld block never carries positive rendered text.
    """

    available = text.get("available") is True
    rendered = text.get("rendered")
    if not available or type(rendered) is not str or not rendered:
        return {"available": False, "rendered": ""}
    if len(rendered) <= _STATE_SUMMARY_LIMIT:
        return {"available": True, "rendered": rendered}
    if type(admitted_value_root) is not str or not admitted_value_root.startswith("sha256:"):
        return {"available": False, "rendered": ""}
    truncated = rendered[:_STATE_SUMMARY_LIMIT] + "…"
    target_root = "sha256:" + hashlib.sha256(truncated.encode("utf-8")).hexdigest()
    receipt = mint_projection_loss_receipt(
        source_schema="lawvm.address_closed_legal_state.v1",
        source_root=admitted_value_root,
        target_schema="lawvm.api.state.summary.v1",
        target_root=target_root,
        omitted_dimensions=("rendered_text_tail",),
        reversibility_class=ReversibilityClass.IRREVERSIBLE,
        retained_exact_source_locator=admitted_value_root,
    )
    return {
        "available": True,
        "rendered": truncated,
        "projection_loss_receipt": receipt.to_canonical_dict(),
    }


AKN_SELECTED_LEGAL_STATE_UNAVAILABLE = "AKN.SELECTED_LEGAL_STATE_UNAVAILABLE"


def refused_akn_projection(
    *,
    statute_id: str,
    metadata: AknDocumentMetadata,
    kind: ProjectionKind,
    as_of: str | None,
    release_id: str,
    profile: str,
    profile_uri: str,
    query_type: ProjectionQueryType,
    territory: str | None,
    diagnostic_mode: AknDiagnosticMode | None,
) -> AknProjectionResult:
    """Qualified AKN envelope with no ``body`` element and no legal text."""

    diagnostic = AknProjectionDiagnostic(
        code=AKN_SELECTED_LEGAL_STATE_UNAVAILABLE,
        path="act",
        detail="selected legal state is not completed for this query; body withheld",
        blocking=True,
    )
    act_contains = "originalVersion" if kind == "source" else "singleVersion"
    territory_attr = f' territory="{territory}"' if territory else ""
    as_of_attr = f' asOf="{as_of}"' if as_of else ""
    xml = (
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        f'<akomaNtoso xmlns="{AKN_NS}" xmlns:lawvm="{LAWVM_AKN_NS}">'
        f'<act contains="{act_contains}" name="main">'
        '<meta><proprietary source="#lawvm">'
        f'<lawvm:projection profile="{profile}" profileUri="{profile_uri}" '
        f'kind="{kind}" release="{release_id}" status="qualified" '
        f'queryType="{query_type}"{territory_attr}{as_of_attr}>'
        f"<lawvm:statuteId>{statute_id}</lawvm:statuteId>"
        f"<lawvm:language>{metadata.language}</lawvm:language>"
        f'<lawvm:diagnostic code="{diagnostic.code}" '
        'path="act" blocking="true">'
        "selected legal state is not completed for this query; body withheld"
        "</lawvm:diagnostic>"
        "</lawvm:projection></proprietary></meta>"
        "</act></akomaNtoso>\n"
    ).encode()
    if b"<body" in xml or b"</body>" in xml:
        raise RuntimeError("refused AKN emitted a body element")
    return AknProjectionResult(
        xml=xml,
        profile=profile,
        profile_uri=profile_uri,
        kind=kind,
        statute_id=statute_id,
        language=metadata.language,
        as_of=as_of,
        status="qualified",
        diagnostics=(diagnostic,),
        node_count=0,
        content_sha256=hashlib.sha256(xml).hexdigest(),
        diagnostic_mode=diagnostic_mode,
        query_type=query_type,
        territory=territory,
    )


def akn_for_selected_read(
    outcome: SelectedLegalStateOutcome,
    statute: IRStatute | None,
    *,
    statute_id: str,
    metadata: AknDocumentMetadata,
    kind: ProjectionKind,
    as_of: str | None,
    release_id: str,
    profile: str,
    profile_uri: str,
    query_type: ProjectionQueryType,
    territory: str | None,
    diagnostic_mode: AknDiagnosticMode | None,
    lifecycle: tuple[AknLifecycleEvent, ...] = (),
) -> AknProjectionResult:
    """Project AKN from an admitted value, or return the body-free refusal."""

    if type(outcome) is not MaterializationCompleted or statute is None:
        return refused_akn_projection(
            statute_id=statute_id,
            metadata=metadata,
            kind=kind,
            as_of=as_of,
            release_id=release_id,
            profile=profile,
            profile_uri=profile_uri,
            query_type=query_type,
            territory=territory,
            diagnostic_mode=diagnostic_mode,
        )
    projected = project_akn_statute(
        statute,
        metadata=metadata,
        kind=kind,
        as_of=as_of,
        release_id=release_id,
        profile=profile,
        profile_uri=profile_uri,
        lifecycle=lifecycle,
        diagnostic_mode=diagnostic_mode,
        query_type=query_type,
        territory=territory,
    )
    digest = outcome.value.value_root.removeprefix("sha256:")
    if len(digest) != 64:
        digest = hashlib.sha256(outcome.value.value_root.encode("utf-8")).hexdigest()
    return AknProjectionResult(
        xml=projected.xml,
        profile=projected.profile,
        profile_uri=projected.profile_uri,
        kind=projected.kind,
        statute_id=projected.statute_id,
        language=projected.language,
        as_of=projected.as_of,
        status=projected.status,
        diagnostics=projected.diagnostics,
        node_count=projected.node_count,
        content_sha256=digest,
        diagnostic_mode=projected.diagnostic_mode,
        query_type=projected.query_type,
        territory=projected.territory,
    )


def outcome_label(outcome: SelectedLegalStateOutcome) -> Literal["admitted", "withheld", "unavailable"]:
    if type(outcome) is MaterializationCompleted:
        return "admitted"
    if type(outcome) is MaterializationWithheld:
        return "withheld"
    return "unavailable"
