"""Synthetic observation tests for Finland exact source-topology compute + check."""

import ast
from dataclasses import fields, replace
from pathlib import Path

from lawvm.finland.base_source_set import (
    BaseSourceRole,
    FinlandBaseSourceReadBinding,
    check_finland_base_source_set,
    compute_finland_base_source_set,
    make_base_source_set_request,
    make_selected_base_source_use,
)
from lawvm.finland.exact_source_topology import (
    ExactSourceTopologyCheckViolation,
    SourceCarrierMarker,
    SourcePopulationChannel,
    SourceRegionKind,
    SourceTopologyOutcome,
    admit_finland_frozen_source_syntax,
    check_finland_exact_source_topology,
    compute_finland_exact_source_topology,
    make_exact_source_topology_request,
)
from lawvm.finland.exact_source_topology.account import (
    account_root_for,
    computation_root_for,
)
from lawvm.finland.exact_source_topology.syntax import FrozenSyntaxAdmissionKind
from lawvm.finland.source_model import content_digest_witness


_AKN = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"
_TIP = "synthetic_exact_source_topology_lab_v0"


def _akn_act(body_inner: str, *, extra_act_children: str = "") -> bytes:
    return (
        f'<akomaNtoso xmlns="{_AKN}">'
        f"<act>"
        f"{extra_act_children}"
        f"<body>{body_inner}</body>"
        f"</act>"
        f"</akomaNtoso>"
    ).encode()


def _bss_and_topology(
    payload: bytes,
    *,
    work_id: str = "lab/1",
    revision_id: str = "rev:lab",
    abridged_gap: bool = False,
):
    digest = content_digest_witness(payload).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id=work_id,
            revision_id=revision_id,
            content_digest=digest,
        )
        for role in roles
    )
    bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=digest,
            observed_digest=digest,
            abridged_gap_marker_present=abridged_gap,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    bss_request = make_base_source_set_request(
        work_id=work_id,
        tip_pin=_TIP,
        selected_uses=uses,
        read_bindings=bindings,
    )
    bss = compute_finland_base_source_set(bss_request)
    assert check_finland_base_source_set(bss_request, bss) == ()
    topology_request = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=bss,
        owned_bytes_by_revision={revision_id: payload},
    )
    return topology_request, compute_finland_exact_source_topology(topology_request)


def test_ordinary_akn_act_produces_closed_topology() -> None:
    payload = _akn_act('<section eId="s1"><num>1</num></section>')
    request, computation = _bss_and_topology(payload)
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    assert computation.topology_root is not None
    assert computation.account.in_population_count >= 2  # body + section
    assert check_finland_exact_source_topology(request, computation) == ()


def test_innermost_carrier_attachments_override_body() -> None:
    # Nested: body contains attachments containing section → innermost wins.
    payload = (
        f'<akomaNtoso xmlns="{_AKN}">'
        "<act><body>"
        '<attachments><section eId="att"/></attachments>'
        "</body></act></akomaNtoso>"
    ).encode()
    request, computation = _bss_and_topology(payload)
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    section = next(
        row
        for attempt in computation.account.attempts
        for row in attempt.occurrences
        if row.local_name == "section"
    )
    assert section.region is SourceRegionKind.ATTACHMENTS
    assert section.channel is SourcePopulationChannel.IN_POPULATION
    assert check_finland_exact_source_topology(request, computation) == ()


def test_dual_body_both_retained_with_markers() -> None:
    payload = (
        f'<akomaNtoso xmlns="{_AKN}">'
        "<act>"
        '<body><section eId="a"/></body>'
        '<body><section eId="b"/></body>'
        "</act></akomaNtoso>"
    ).encode()
    request, computation = _bss_and_topology(payload)
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    bodies = [
        row
        for attempt in computation.account.attempts
        for row in attempt.occurrences
        if row.local_name == "body"
    ]
    assert len(bodies) == 2
    markers = {body.carrier_marker for body in bodies}
    assert SourceCarrierMarker.PRIMARY_BODY in markers
    assert SourceCarrierMarker.NESTED_OR_REPEATED_BODY in markers
    assert check_finland_exact_source_topology(request, computation) == ()


def test_c2_doctype_withheld_via_parser_docinfo() -> None:
    payload = b"<!DOCTYPE act><act xmlns=''><body/></act>"
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_DOCTYPE
    assert admission.syntax is None
    request, computation = _bss_and_topology(payload, work_id="lab/doctype")
    assert computation.outcome is SourceTopologyOutcome.WITHHELD
    assert all(
        attempt.occurrences == () for attempt in computation.account.attempts
    )
    assert check_finland_exact_source_topology(request, computation) == ()


def test_c2_cdata_doctype_lookalike_does_not_refuse() -> None:
    payload = (
        f'<akomaNtoso xmlns="{_AKN}">'
        "<act><body>"
        "<p><![CDATA[<!DOCTYPE act>]]></p>"
        "</body></act></akomaNtoso>"
    ).encode()
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.kind is FrozenSyntaxAdmissionKind.ADMITTED
    request, computation = _bss_and_topology(payload, work_id="lab/cdata")
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    assert check_finland_exact_source_topology(request, computation) == ()


def test_malformed_xml_withheld_not_unavailable() -> None:
    payload = b"<act><body>"
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED
    request, computation = _bss_and_topology(payload, work_id="lab/malformed")
    assert computation.outcome is SourceTopologyOutcome.WITHHELD
    assert check_finland_exact_source_topology(request, computation) == ()


def test_c3_empty_selection_unavailable_zero_attempts() -> None:
    bss_request = make_base_source_set_request(
        work_id="lab/empty",
        tip_pin=_TIP,
        selected_uses=(),
        read_bindings=(),
    )
    bss = compute_finland_base_source_set(bss_request)
    topology_request = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=bss,
        owned_bytes_by_revision={},
    )
    computation = compute_finland_exact_source_topology(topology_request)
    assert computation.outcome is SourceTopologyOutcome.UNAVAILABLE
    assert computation.account.attempts == ()
    assert computation.account.empty_selection is True
    assert check_finland_exact_source_topology(topology_request, computation) == ()


def test_digest_mismatch_contradicted() -> None:
    good = _akn_act("<section/>")
    digest = content_digest_witness(good).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id="lab/mismatch",
            revision_id="rev:mismatch",
            content_digest=digest,
        )
        for role in roles
    )
    bindings = tuple(
        FinlandBaseSourceReadBinding(
            role=role,
            expected_digest=digest,
            observed_digest=digest,
            abridged_gap_marker_present=False,
            pairing_group="consolidated_akn",
        )
        for role in roles
    )
    bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id="lab/mismatch",
            tip_pin=_TIP,
            selected_uses=uses,
            read_bindings=bindings,
        )
    )
    bad_bytes = _akn_act("<section/><section/>")
    request = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=bss,
        owned_bytes_by_revision={"rev:mismatch": bad_bytes},
    )
    computation = compute_finland_exact_source_topology(request)
    assert computation.outcome is SourceTopologyOutcome.CONTRADICTED
    assert check_finland_exact_source_topology(request, computation) == ()


def test_checker_rejects_subset_account() -> None:
    payload = _akn_act(
        '<section eId="s1"/><section eId="s2"/>'
    )
    request, honest = _bss_and_topology(payload)
    assert check_finland_exact_source_topology(request, honest) == ()
    attempt = honest.account.attempts[0]
    # Drop one in-population occurrence and reseal roots (hostile subset).
    kept = tuple(attempt.occurrences[:-1])
    hostile_attempt = replace(
        attempt,
        occurrences=kept,
        attempt_root=attempt.attempt_root,  # will rehash via account helper path
    )
    from lawvm.finland.exact_source_topology.account import attempt_root_for
    from lawvm.finland.exact_source_topology.population import population_root_for

    hostile_attempt = replace(
        hostile_attempt,
        population_root=population_root_for(
            revision_id=hostile_attempt.revision_id,
            syntax_root=hostile_attempt.syntax_root or "",
            occurrences=kept,
        ),
        attempt_root=attempt_root_for(
            revision_id=hostile_attempt.revision_id,
            disposition=hostile_attempt.disposition,
            owned_bytes_digest=hostile_attempt.owned_bytes_digest,
            syntax_root=hostile_attempt.syntax_root,
            population_root=population_root_for(
                revision_id=hostile_attempt.revision_id,
                syntax_root=hostile_attempt.syntax_root or "",
                occurrences=kept,
            ),
            occurrences=kept,
            role_use_roots=hostile_attempt.role_use_roots,
            residual_codes=hostile_attempt.residual_codes,
        ),
    )
    in_count = sum(
        1
        for row in kept
        if row.channel is SourcePopulationChannel.IN_POPULATION
    )
    out_count = sum(
        1
        for row in kept
        if row.channel is SourcePopulationChannel.OUT_OF_POPULATION
    )
    account = replace(
        honest.account,
        attempts=(hostile_attempt,),
        in_population_count=in_count,
        out_of_population_count=out_count,
    )
    account = replace(
        account,
        account_root=account_root_for(
            **{
                f.name: getattr(account, f.name)
                for f in fields(account)
                if f.name != "account_root"
            }
        ),
    )
    hostile = replace(
        honest,
        account=account,
        topology_root=None,
        outcome=SourceTopologyOutcome.PRODUCED,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=SourceTopologyOutcome.PRODUCED,
            account_root=account.account_root,
            topology_root=None,
        ),
    )
    violations = check_finland_exact_source_topology(request, hostile)
    assert ExactSourceTopologyCheckViolation.POPULATION_SUBSET in violations


def test_checker_module_does_not_import_producer() -> None:
    check_path = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/exact_source_topology/check.py"
    )
    tree = ast.parse(check_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module)
    joined = " ".join(sorted(imported))
    assert "exact_source_topology.compute" not in joined
    assert "enactment_genesis" not in joined
    assert "compiler_source_selection" not in joined
    assert "chapter_seed" not in joined
    assert "replay_pipeline" not in joined


def test_land_modules_do_not_mint_origin_or_serve() -> None:
    package = (
        Path(__file__).resolve().parents[1]
        / "src/lawvm/finland/exact_source_topology"
    )
    forbidden_names = {
        "CheckedFinlandBaseOrigin",
        "initial_state",
        "BaseHistoryOrigin",
        "fi_xml_to_ir_node",
        "LegalTopologyValue",
    }
    for path in package.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id not in forbidden_names, path.name
            elif isinstance(node, ast.Attribute):
                assert node.attr not in forbidden_names, path.name


def test_utf16_doctype_refused_via_docinfo() -> None:
    payload = (
        '<?xml version="1.0" encoding="UTF-16"?>'
        "<!DOCTYPE act>"
        f'<akomaNtoso xmlns="{_AKN}"><act><body/></act></akomaNtoso>'
    ).encode("utf-16")
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_DOCTYPE


def test_aggregate_priority_contradicted_over_withheld() -> None:
    # Two revisions: one digest mismatch (Contradicted), one DOCTYPE (Withheld).
    good = _akn_act("<section/>")
    digest_good = content_digest_witness(good).digest
    doctype = b"<!DOCTYPE act><act xmlns=''><body/></act>"
    digest_doctype = content_digest_witness(doctype).digest
    uses = (
        make_selected_base_source_use(
            role=BaseSourceRole.METADATA_EXPRESSION,
            work_id="lab/fold",
            revision_id="rev:good",
            content_digest=digest_good,
        ),
        make_selected_base_source_use(
            role=BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
            work_id="lab/fold",
            revision_id="rev:doctype",
            content_digest=digest_doctype,
        ),
        make_selected_base_source_use(
            role=BaseSourceRole.BODY_TEXT_EXPRESSION,
            work_id="lab/fold",
            revision_id="rev:good",
            content_digest=digest_good,
        ),
    )
    bindings = (
        FinlandBaseSourceReadBinding(
            role=BaseSourceRole.METADATA_EXPRESSION,
            expected_digest=digest_good,
            observed_digest=digest_good,
            abridged_gap_marker_present=False,
            pairing_group="consolidated_akn",
        ),
        FinlandBaseSourceReadBinding(
            role=BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
            expected_digest=digest_doctype,
            observed_digest=digest_doctype,
            abridged_gap_marker_present=False,
            pairing_group="consolidated_akn",
        ),
        FinlandBaseSourceReadBinding(
            role=BaseSourceRole.BODY_TEXT_EXPRESSION,
            expected_digest=digest_good,
            observed_digest=digest_good,
            abridged_gap_marker_present=False,
            pairing_group="consolidated_akn",
        ),
    )
    bss = compute_finland_base_source_set(
        make_base_source_set_request(
            work_id="lab/fold",
            tip_pin=_TIP,
            selected_uses=uses,
            read_bindings=bindings,
        )
    )
    # Poison good revision bytes so digest mismatches while doctype withholds.
    poisoned = _akn_act("<section/><section/>")
    request = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=bss,
        owned_bytes_by_revision={
            "rev:good": poisoned,
            "rev:doctype": doctype,
        },
    )
    computation = compute_finland_exact_source_topology(request)
    assert computation.outcome is SourceTopologyOutcome.CONTRADICTED
    assert check_finland_exact_source_topology(request, computation) == ()
