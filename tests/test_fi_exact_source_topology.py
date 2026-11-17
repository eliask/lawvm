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


def _poison_carriers_to_body(namespace_uri: str, local_name: str):
    """Module-level poison (0 free vars) for checker __code__ substitution."""
    del namespace_uri
    if local_name in ("body", "attachments", "schedules"):
        return SourceRegionKind.BODY
    return None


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
    assert check_finland_exact_source_topology(request, computation).violations == ()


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
    assert check_finland_exact_source_topology(request, computation).violations == ()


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
    assert check_finland_exact_source_topology(request, computation).violations == ()


def test_doctype_withheld_via_parser_docinfo() -> None:
    payload = b"<!DOCTYPE act><act xmlns=''><body/></act>"
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_DOCTYPE
    assert admission.syntax is None
    request, computation = _bss_and_topology(payload, work_id="lab/doctype")
    assert computation.outcome is SourceTopologyOutcome.WITHHELD
    assert all(
        attempt.occurrences == () for attempt in computation.account.attempts
    )
    assert check_finland_exact_source_topology(request, computation).violations == ()


def test_cdata_doctype_lookalike_does_not_refuse() -> None:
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
    assert check_finland_exact_source_topology(request, computation).violations == ()


def test_malformed_xml_withheld_not_unavailable() -> None:
    payload = b"<act><body>"
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED
    request, computation = _bss_and_topology(payload, work_id="lab/malformed")
    assert computation.outcome is SourceTopologyOutcome.WITHHELD
    assert check_finland_exact_source_topology(request, computation).violations == ()


def test_empty_selection_unavailable_zero_attempts() -> None:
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
    assert check_finland_exact_source_topology(topology_request, computation).violations == ()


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
    assert check_finland_exact_source_topology(request, computation).violations == ()


def test_checker_rejects_subset_account() -> None:
    payload = _akn_act(
        '<section eId="s1"/><section eId="s2"/>'
    )
    request, honest = _bss_and_topology(payload)
    assert check_finland_exact_source_topology(request, honest).violations == ()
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
    violations = check_finland_exact_source_topology(request, hostile).violations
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
    assert check_finland_exact_source_topology(request, computation).violations == ()


def _reseal_attempt(attempt):
    from lawvm.finland.exact_source_topology.account import attempt_root_for
    from lawvm.finland.exact_source_topology.population import population_root_for

    population_root = attempt.population_root
    if attempt.syntax_root is not None and attempt.occurrences:
        population_root = population_root_for(
            revision_id=attempt.revision_id,
            syntax_root=attempt.syntax_root,
            occurrences=attempt.occurrences,
        )
    return replace(
        attempt,
        population_root=population_root,
        attempt_root=attempt_root_for(
            revision_id=attempt.revision_id,
            disposition=attempt.disposition,
            owned_bytes_digest=attempt.owned_bytes_digest,
            syntax_root=attempt.syntax_root,
            population_root=population_root,
            occurrences=attempt.occurrences,
            role_use_roots=attempt.role_use_roots,
            residual_codes=attempt.residual_codes,
        ),
    )


def _reseal_computation(computation, attempts, *, outcome=None, **account_changes):
    from lawvm.finland.exact_source_topology.account import (
        SourceAttemptDisposition,
        topology_root_for,
    )

    attempts = tuple(_reseal_attempt(a) for a in attempts)
    account = replace(
        computation.account,
        attempts=attempts,
        attempt_count=len(attempts),
        in_population_count=sum(
            1
            for a in attempts
            for row in a.occurrences
            if row.channel is SourcePopulationChannel.IN_POPULATION
        ),
        out_of_population_count=sum(
            1
            for a in attempts
            for row in a.occurrences
            if row.channel is SourcePopulationChannel.OUT_OF_POPULATION
        ),
        produced_attempt_count=sum(
            1 for a in attempts if a.disposition is SourceAttemptDisposition.PRODUCED
        ),
        withheld_attempt_count=sum(
            1 for a in attempts if a.disposition is SourceAttemptDisposition.WITHHELD
        ),
        unavailable_attempt_count=sum(
            1
            for a in attempts
            if a.disposition is SourceAttemptDisposition.UNAVAILABLE
        ),
        contradicted_attempt_count=sum(
            1
            for a in attempts
            if a.disposition is SourceAttemptDisposition.CONTRADICTED
        ),
        **account_changes,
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
    resolved_outcome = computation.outcome if outcome is None else outcome
    topology_root = None
    if resolved_outcome is SourceTopologyOutcome.PRODUCED:
        topology_root = topology_root_for(
            request_root=computation.request.request_root,
            account_root=account.account_root,
            outcome=resolved_outcome,
            attempt_roots=tuple(a.attempt_root for a in attempts),
        )
    return replace(
        computation,
        account=account,
        outcome=resolved_outcome,
        topology_root=topology_root,
        computation_root=computation_root_for(
            request_root=computation.request.request_root,
            outcome=resolved_outcome,
            account_root=account.account_root,
            topology_root=topology_root,
        ),
    )


def test_missing_selected_revision_one_unavailable_attempt_no_surrogate() -> None:
    """One attempt per actual selected revision; no missing-revision:N surrogate."""
    from lawvm.finland.exact_source_topology.account import SourceAttemptDisposition

    raw = b"<act><body/></act>"
    digest = content_digest_witness(raw).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id="lab/missing",
            revision_id="selected-present" if i == 0 else "selected-missing",
            content_digest=digest,
        )
        for i, role in enumerate(roles)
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
            work_id="lab/missing",
            tip_pin=_TIP,
            selected_uses=uses,
            read_bindings=bindings,
        )
    )
    assert check_finland_base_source_set(bss.request, bss) == ()
    request = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=bss,
        owned_bytes_by_revision={"selected-present": raw},
    )
    assert len(request.selected_uses) == 3
    computation = compute_finland_exact_source_topology(request)
    attempt_ids = tuple(a.revision_id for a in computation.account.attempts)
    assert attempt_ids == ("selected-present", "selected-missing")
    assert all(not rid.startswith("missing-revision:") for rid in attempt_ids)
    missing = next(
        a for a in computation.account.attempts if a.revision_id == "selected-missing"
    )
    assert missing.disposition is SourceAttemptDisposition.UNAVAILABLE
    assert computation.outcome is SourceTopologyOutcome.UNAVAILABLE
    # Dropping the missing revision and promoting to Produced must be rejected.
    present = next(
        a for a in computation.account.attempts if a.revision_id == "selected-present"
    )
    hostile = _reseal_computation(
        computation, (present,), outcome=SourceTopologyOutcome.PRODUCED
    )
    violations = check_finland_exact_source_topology(request, hostile).violations
    assert violations
    assert ExactSourceTopologyCheckViolation.ATTEMPT_SET_MISMATCH in violations or (
        ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT in violations
    )


def test_owned_row_revision_splice_rejected_while_bss_roots_kept() -> None:
    """Splicing an owned revision under fixed BSS selected uses is rejected."""
    from lawvm.finland.exact_source_topology.request import (
        exact_source_topology_request_root,
    )

    request, _honest = _bss_and_topology(b"<act><body/></act>")
    spliced_raw = b"<act><body><unselected/></body></act>"
    spliced_digest = content_digest_witness(spliced_raw).digest
    spliced_row = replace(
        request.owned_byte_rows[0],
        revision_id="unselected-revision",
        owned_bytes=spliced_raw,
        expected_content_digest=spliced_digest,
        observed_content_digest=spliced_digest,
    )
    spliced_request = replace(request, owned_byte_rows=(spliced_row,))
    spliced_request = replace(
        spliced_request,
        request_root=exact_source_topology_request_root(
            **{
                f.name: getattr(spliced_request, f.name)
                for f in fields(spliced_request)
                if f.name != "request_root"
            }
        ),
    )
    assert spliced_request.bss_request_root == request.bss_request_root
    assert spliced_request.selected_uses == request.selected_uses
    computation = compute_finland_exact_source_topology(spliced_request)
    # Selected revision lacks matching owned bytes → Unavailable, not Produced.
    assert computation.outcome is not SourceTopologyOutcome.PRODUCED
    violations = check_finland_exact_source_topology(spliced_request, computation).violations
    assert ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE in violations


def test_checker_rejects_promoted_unsupported_envelope_and_doctored_refusal() -> None:
    """Checker derives disposition/residuals; ignores resealed terminals."""
    from lawvm.finland.exact_source_topology.account import SourceAttemptDisposition

    bad_request, bad = _bss_and_topology(b"<akomaNtoso><act/><doc/></akomaNtoso>")
    assert bad.outcome is SourceTopologyOutcome.WITHHELD
    assert check_finland_exact_source_topology(bad_request, bad).violations == ()
    promoted = _reseal_computation(
        bad,
        (
            replace(
                bad.account.attempts[0],
                disposition=SourceAttemptDisposition.PRODUCED,
                residual_codes=(),
            ),
        ),
        outcome=SourceTopologyOutcome.PRODUCED,
    )
    violations = check_finland_exact_source_topology(bad_request, promoted).violations
    assert violations
    assert ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH in violations or (
        ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT in violations
    )

    request, honest = _bss_and_topology(
        b'<act><body><section eId="a"/><section eId="b"/></body></act>'
    )
    a = honest.account.attempts[0]
    doctored = _reseal_computation(
        honest,
        (
            replace(
                a,
                owned_bytes_digest="unrelated-digest",
                role_use_roots=("unselected-use",),
            ),
        ),
    )
    assert check_finland_exact_source_topology(request, doctored).violations

    from lawvm.finland.exact_source_topology.account import (
        attempt_root_for,
        topology_root_for,
    )

    forced = replace(
        a,
        population_root=None,
        attempt_root=attempt_root_for(
            revision_id=a.revision_id,
            disposition=a.disposition,
            owned_bytes_digest=a.owned_bytes_digest,
            syntax_root=a.syntax_root,
            population_root=None,
            occurrences=a.occurrences,
            role_use_roots=a.role_use_roots,
            residual_codes=a.residual_codes,
        ),
    )
    account = replace(honest.account, attempts=(forced,))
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
    topology_root = topology_root_for(
        request_root=request.request_root,
        account_root=account.account_root,
        outcome=SourceTopologyOutcome.PRODUCED,
        attempt_roots=(forced.attempt_root,),
    )
    no_pop = replace(
        honest,
        account=account,
        topology_root=topology_root,
        outcome=SourceTopologyOutcome.PRODUCED,
        computation_root=computation_root_for(
            request_root=request.request_root,
            outcome=SourceTopologyOutcome.PRODUCED,
            account_root=account.account_root,
            topology_root=topology_root,
        ),
    )
    assert (
        ExactSourceTopologyCheckViolation.ATTEMPT_SHAPE_MISMATCH
        in check_finland_exact_source_topology(request, no_pop).violations
    )

    duplicate = _reseal_computation(
        honest, (replace(a, residual_codes=("invented-residual",)), a)
    )
    assert (
        ExactSourceTopologyCheckViolation.DUPLICATE_ATTEMPT_REVISION
        in check_finland_exact_source_topology(request, duplicate).violations
    )

    doctype_request, doctype = _bss_and_topology(b"<!DOCTYPE act><act><body/></act>")
    invented = _reseal_computation(
        doctype,
        (
            replace(
                doctype.account.attempts[0],
                occurrences=a.occurrences,
                residual_codes=(),
                owned_bytes_digest="unrelated-digest",
                role_use_roots=(),
            ),
        ),
    )
    assert check_finland_exact_source_topology(doctype_request, invented).violations


def test_document_level_comments_and_pis_retained_out_of_population() -> None:
    """Comments/PIs before and after the document element are retained in order."""
    payload = (
        b"<?before proof?><!--before--><act><body/></act><!--after--><?after proof?>"
    )
    request, computation = _bss_and_topology(payload)
    attempt = computation.account.attempts[0]
    assert attempt.syntax_root is not None
    admission = admit_finland_frozen_source_syntax(payload)
    assert admission.syntax is not None
    assert len(admission.syntax.leading_units) == 2
    assert len(admission.syntax.trailing_units) == 2
    document = admission.syntax.document_element
    assert document is not None
    # True document order: before PI, before comment, act, body, after comment, after PI.
    ordered_units = (
        *admission.syntax.leading_units,
        document,
        *document.children,
        *admission.syntax.trailing_units,
    )
    assert tuple(unit.document_order_index for unit in ordered_units) == (
        0,
        1,
        2,
        3,
        4,
        5,
    )
    peripheral = [
        row
        for row in attempt.occurrences
        if row.region is SourceRegionKind.RETAINED_NON_ELEMENT
        and row.parent_occurrence_id is None
        and row.source_path.startswith(("/leading/", "/trailing/"))
    ]
    assert len(peripheral) == 4
    assert all(
        row.channel is SourcePopulationChannel.OUT_OF_POPULATION for row in peripheral
    )
    assert computation.outcome is SourceTopologyOutcome.PRODUCED
    assert check_finland_exact_source_topology(request, computation).violations == ()


def test_duplicate_source_identifier_withheld_with_conflict_residual() -> None:
    """Duplicate eId keeps both rows, withholds, and records a conflict residual."""
    payload = b'<act><body><section eId="same"/><section eId="same"/></body></act>'
    request, computation = _bss_and_topology(payload)
    attempt = computation.account.attempts[0]
    sections = [row for row in attempt.occurrences if row.local_name == "section"]
    assert len(sections) == 2
    assert "source_identifier_conflict" in attempt.residual_codes
    assert computation.outcome is SourceTopologyOutcome.WITHHELD
    assert computation.topology_root is None
    assert check_finland_exact_source_topology(request, computation).violations == ()

    # Distinct-id control remains Produced.
    ok_request, ok = _bss_and_topology(
        b'<act><body><section eId="a"/><section eId="b"/></body></act>'
    )
    assert ok.outcome is SourceTopologyOutcome.PRODUCED
    assert check_finland_exact_source_topology(ok_request, ok).violations == ()

    # Deleting conflict evidence / promoting terminal is rejected.
    from lawvm.finland.exact_source_topology.account import SourceAttemptDisposition

    promoted = _reseal_computation(
        computation,
        (
            replace(
                attempt,
                disposition=SourceAttemptDisposition.PRODUCED,
                residual_codes=(),
            ),
        ),
        outcome=SourceTopologyOutcome.PRODUCED,
    )
    assert check_finland_exact_source_topology(request, promoted).violations


def test_producer_and_checker_do_not_share_region_dispatch() -> None:
    """Region classification callables are independent objects."""
    import lawvm.finland.exact_source_topology.check as checker
    import lawvm.finland.exact_source_topology.compute as producer
    import lawvm.finland.exact_source_topology.population as population

    assert not hasattr(population, "carrier_region_kind")
    assert (
        producer._producer_carrier_region_kind
        is not checker._checker_carrier_region_kind
    )
    request, honest = _bss_and_topology(
        b"<act><body/><attachments><section/></attachments></act>"
    )
    assert check_finland_exact_source_topology(request, honest).violations == ()
    section = next(
        row
        for row in honest.account.attempts[0].occurrences
        if row.local_name == "section"
    )
    assert section.region is SourceRegionKind.ATTACHMENTS

    # Poisoning the checker's local dispatch flips acceptance of an honest account.
    # Replacement code resolves names via the checker's module globals.
    old_code = checker._checker_carrier_region_kind.__code__
    try:
        checker._checker_carrier_region_kind.__code__ = (
            _poison_carriers_to_body.__code__
        )
        violations = check_finland_exact_source_topology(request, honest).violations
        assert ExactSourceTopologyCheckViolation.REGION_MISMATCH in violations or (
            ExactSourceTopologyCheckViolation.OCCURRENCE_MISMATCH in violations
        )
    finally:
        checker._checker_carrier_region_kind.__code__ = old_code


def test_parser_capacity_refusal_is_unavailable_not_malformed() -> None:
    """Explicit parser depth refusal → Unavailable; ordinary malformed → Withheld."""
    from lawvm.finland.exact_source_topology.account import SourceAttemptDisposition
    from lawvm.finland.exact_source_topology.syntax import FrozenSyntaxAdmissionKind

    raw = b"<act><body>" + b"<x>" * 300 + b"</x>" * 300 + b"</body></act>"
    admission = admit_finland_frozen_source_syntax(raw)
    assert admission.kind is FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE
    assert admission.diagnostic is not None
    assert "parser_capacity:" in admission.diagnostic
    request, computation = _bss_and_topology(raw, work_id="lab/capacity")
    assert computation.outcome is SourceTopologyOutcome.UNAVAILABLE
    assert all(
        a.disposition is SourceAttemptDisposition.UNAVAILABLE
        for a in computation.account.attempts
    )
    assert check_finland_exact_source_topology(request, computation).violations == ()
    # Ordinary malformed remains Withheld.
    malformed_request, malformed = _bss_and_topology(
        b"<act><body>", work_id="lab/malformed2"
    )
    assert malformed.outcome is SourceTopologyOutcome.WITHHELD
    assert check_finland_exact_source_topology(malformed_request, malformed).violations == ()
    # Tag-name mismatch whose diagnostic embeds XML_PARSE_HUGE must not be
    # treated as a capacity refusal.
    spoof_request, spoof = _bss_and_topology(
        b"<act><body><XML_PARSE_HUGE></body></act>", work_id="lab/capacity_spoof"
    )
    spoof_admission = admit_finland_frozen_source_syntax(
        b"<act><body><XML_PARSE_HUGE></body></act>"
    )
    assert spoof_admission.kind is FrozenSyntaxAdmissionKind.WITHHELD_MALFORMED
    assert spoof.outcome is SourceTopologyOutcome.WITHHELD
    assert check_finland_exact_source_topology(spoof_request, spoof).violations == ()


def test_syntax_root_memory_error_during_freeze_is_unavailable() -> None:
    """MemoryError inside syntax-root construction classifies as Unavailable."""
    import lawvm.finland.exact_source_topology.syntax as freezer
    from lawvm.finland.exact_source_topology.account import SourceAttemptDisposition
    from lawvm.finland.exact_source_topology.syntax import FrozenSyntaxAdmissionKind

    request, _honest = _bss_and_topology(b"<act><body/></act>", work_id="lab/mem")
    saved = freezer.syntax_root_for

    def _raise_memory_error(**_kwargs: object) -> str:
        raise MemoryError("bounded injected syntax-root allocation failure")

    try:
        vars(freezer)["syntax_root_for"] = _raise_memory_error
        admission = admit_finland_frozen_source_syntax(b"<act><body/></act>")
        assert admission.kind is FrozenSyntaxAdmissionKind.UNAVAILABLE_RESOURCE
        assert admission.diagnostic is not None
        assert "freeze_refusal:MemoryError:" in admission.diagnostic
        computation = compute_finland_exact_source_topology(request)
        assert computation.outcome is SourceTopologyOutcome.UNAVAILABLE
        assert all(
            a.disposition is SourceAttemptDisposition.UNAVAILABLE
            for a in computation.account.attempts
        )
        assert check_finland_exact_source_topology(request, computation).violations == ()
    finally:
        vars(freezer)["syntax_root_for"] = saved


def test_coordinated_selected_use_record_and_byte_splice_rejected() -> None:
    """Carried selected-use roots must match canonical roots of record fields."""
    from lawvm.finland.base_source_set.request import selected_base_source_use_root
    from lawvm.finland.exact_source_topology.request import (
        exact_source_topology_request_root,
    )

    request, _honest = _bss_and_topology(b"<act><body/></act>")
    spliced_raw = b"<act><body><unselected/></body></act>"
    spliced_digest = content_digest_witness(spliced_raw).digest
    spliced_row = replace(
        request.owned_byte_rows[0],
        revision_id="unselected-revision",
        owned_bytes=spliced_raw,
        expected_content_digest=spliced_digest,
        observed_content_digest=spliced_digest,
    )
    spliced_uses = tuple(
        replace(use, revision_id="unselected-revision", content_digest=spliced_digest)
        for use in request.selected_uses
    )
    coordinated = replace(
        request, owned_byte_rows=(spliced_row,), selected_uses=spliced_uses
    )
    coordinated = replace(
        coordinated,
        request_root=exact_source_topology_request_root(
            **{
                f.name: getattr(coordinated, f.name)
                for f in fields(coordinated)
                if f.name != "request_root"
            }
        ),
    )
    assert coordinated.selected_use_roots == request.selected_use_roots
    assert coordinated.bss_request_root == request.bss_request_root
    assert coordinated.bss_account_root == request.bss_account_root
    assert coordinated.bss_claim_root == request.bss_claim_root
    assert coordinated.bss_source_set_root == request.bss_source_set_root
    assert all(
        use.selected_use_root
        != selected_base_source_use_root(
            **{
                f.name: getattr(use, f.name)
                for f in fields(use)
                if f.name != "selected_use_root"
            }
        )
        for use in coordinated.selected_uses
    )
    computation = compute_finland_exact_source_topology(coordinated)
    violations = check_finland_exact_source_topology(coordinated, computation).violations
    assert ExactSourceTopologyCheckViolation.SELECTED_USE_CORRESPONDENCE in violations


def test_checker_selected_revision_denominator_independent_of_producer() -> None:
    """Missing selected revision must not vanish via a shared enumerator poison."""
    import lawvm.finland.exact_source_topology.check as checker
    import lawvm.finland.exact_source_topology.compute as producer
    import lawvm.finland.exact_source_topology.request as request_module
    from lawvm.finland.exact_source_topology.account import SourceAttemptDisposition

    raw = b"<act><body/></act>"
    digest = content_digest_witness(raw).digest
    roles = (
        BaseSourceRole.METADATA_EXPRESSION,
        BaseSourceRole.BODY_STRUCTURE_EXPRESSION,
        BaseSourceRole.BODY_TEXT_EXPRESSION,
    )
    uses = tuple(
        make_selected_base_source_use(
            role=role,
            work_id="lab/missing-enum",
            revision_id="selected-present" if i == 0 else "selected-missing",
            content_digest=digest,
        )
        for i, role in enumerate(roles)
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
            work_id="lab/missing-enum",
            tip_pin=_TIP,
            selected_uses=uses,
            read_bindings=bindings,
        )
    )
    assert check_finland_base_source_set(bss.request, bss) == ()
    request = make_exact_source_topology_request(
        tip_pin=_TIP,
        bss_computation=bss,
        owned_bytes_by_revision={"selected-present": raw},
    )
    honest = compute_finland_exact_source_topology(request)
    assert honest.outcome is SourceTopologyOutcome.UNAVAILABLE
    assert tuple(a.revision_id for a in honest.account.attempts) == (
        "selected-present",
        "selected-missing",
    )
    assert check_finland_exact_source_topology(request, honest).violations == ()

    assert (
        request_module.selected_revisions_from_uses
        is producer.selected_revisions_from_uses
    )
    assert (
        checker._checker_selected_revisions
        is not request_module.selected_revisions_from_uses
    )

    def only_first_revision(selected_uses):
        return (selected_uses[0].revision_id,) if selected_uses else ()

    shared = request_module.selected_revisions_from_uses
    old_code = shared.__code__
    try:
        shared.__code__ = only_first_revision.__code__
        poisoned = compute_finland_exact_source_topology(request)
        assert poisoned.outcome is SourceTopologyOutcome.PRODUCED
        assert tuple(a.revision_id for a in poisoned.account.attempts) == (
            "selected-present",
        )
        violations = check_finland_exact_source_topology(request, poisoned).violations
        assert ExactSourceTopologyCheckViolation.ATTEMPT_SET_MISMATCH in violations or (
            ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT in violations
        )
    finally:
        shared.__code__ = old_code

    # Restored enumerator still refuses the poisoned candidate.
    restored = check_finland_exact_source_topology(request, poisoned).violations
    assert restored
    assert all(
        a.disposition is SourceAttemptDisposition.UNAVAILABLE
        or a.revision_id == "selected-present"
        for a in honest.account.attempts
    )


def test_nonproduced_bss_gap_flag_erasure_rejected() -> None:
    """Retained BSS facts block Produced even if inherited_bss_gap is erased."""
    from lawvm.finland.base_source_set.account import BaseSourceSetOutcome
    from lawvm.finland.exact_source_topology.request import (
        exact_source_topology_request_root,
    )

    request, honest = _bss_and_topology(b"<act><body/></act>", abridged_gap=True)
    assert request.inherited_bss_gap
    assert request.bss_outcome is not BaseSourceSetOutcome.PRODUCED
    assert request.bss_source_set_root is None
    assert honest.outcome is SourceTopologyOutcome.WITHHELD
    assert check_finland_exact_source_topology(request, honest).violations == ()

    changed = replace(request, inherited_bss_gap=False)
    changed = replace(
        changed,
        request_root=exact_source_topology_request_root(
            **{
                f.name: getattr(changed, f.name)
                for f in fields(changed)
                if f.name != "request_root"
            }
        ),
    )
    assert changed.bss_request_root == request.bss_request_root
    assert changed.bss_account_root == request.bss_account_root
    assert changed.bss_claim_root == request.bss_claim_root
    candidate = compute_finland_exact_source_topology(changed)
    violations = check_finland_exact_source_topology(changed, candidate).violations
    assert candidate.outcome is not SourceTopologyOutcome.PRODUCED
    assert violations
    assert (
        ExactSourceTopologyCheckViolation.PRODUCED_WITH_BSS_GAP in violations
        or ExactSourceTopologyCheckViolation.ACCOUNT_FLAG_MISMATCH in violations
        or ExactSourceTopologyCheckViolation.OUTCOME_INCONSISTENT in violations
    )


def test_embedded_request_content_splice_rejected() -> None:
    """Embedded request must match the fixed request, including own root integrity."""
    request, honest = _bss_and_topology(b"<act><body/></act>")
    assert check_finland_exact_source_topology(request, honest).violations == ()
    from lawvm.finland.exact_source_topology.request import (
        exact_source_topology_request_root,
    )

    spliced_embedded = replace(
        request,
        parser_freeze_policy_id="unbound-policy",
        bss_claim_root="unbound-claim",
        bss_account_root="unbound-account",
        read_bindings=(),
    )
    assert spliced_embedded.request_root == request.request_root
    assert (
        exact_source_topology_request_root(
            **{
                f.name: getattr(spliced_embedded, f.name)
                for f in fields(spliced_embedded)
                if f.name != "request_root"
            }
        )
        != request.request_root
    )
    hostile = replace(honest, request=spliced_embedded)
    violations = check_finland_exact_source_topology(request, hostile).violations
    assert ExactSourceTopologyCheckViolation.REQUEST_CONTENT_MISMATCH in violations
