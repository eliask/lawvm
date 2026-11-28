"""Synthetic controls for the read-only CNF foundation seam."""

import ast
from dataclasses import replace
import json
from pathlib import Path
from collections import Counter
from typing import cast

import pytest

from lawvm.core.cnf_foundation import (
    CNFAttribute,
    CNFAccount,
    CNFCheckReport,
    CNFCheckStatus,
    CNFError,
    CNFFacet,
    CNFDisposition,
    CNFOneSidedDiagnosticStatus,
    CNFOneSidedDiagnosticError,
    CNFExtension,
    CNFIntrinsicIdentity,
    CNFPredecessorEvidence,
    CNFProfile,
    CNFProjection,
    CNFResidual,
    CNFSelectedState,
    CNFSelectedStateContext,
    CNFStateUnit,
    CNFStatus,
    check_cnf_projection,
    diagnose_cnf_one_sided_projection,
    diagnose_cnf_one_sided_snapshot,
    project_selected_state,
)
from lawvm.substrate.roots import leaf_hash

def _context(*, as_of: str = "2024-01-01") -> CNFSelectedStateContext:
    return CNFSelectedStateContext(
        jurisdiction="zz",
        frontend_id="synthetic",
        work_id="zz:act:1",
        as_of=as_of,
        applicability_id="all",
        language="und",
        branch_id="main",
        selected_source_id="source:1",
        history_head="sha256:" + "1" * 64,
        source_account_head="sha256:" + "2" * 64,
        transition_account_head="sha256:" + "3" * 64,
    )


def _identity(name: str, incarnation: str = "inc-1") -> CNFIntrinsicIdentity:
    return CNFIntrinsicIdentity(entity_id=f"entity:{name}", incarnation_id=incarnation)


def _selected(
    units: tuple[CNFStateUnit, ...],
    *,
    profile: CNFProfile,
    context: CNFSelectedStateContext | None = None,
) -> CNFSelectedState:
    chosen_context = context or _context()
    return CNFSelectedState(
        context=chosen_context,
        context_root=chosen_context.context_root(),
        profile_id=profile.profile_id,
        profile_root=profile.profile_root(),
        legal_state_root=leaf_hash("test.selected.legal_state", {"state": "typed"}),
        units=units,
    )


def _unit(name: str, *, parent: str | None = None, text: str = "text") -> CNFStateUnit:
    return CNFStateUnit.build(
        identity=_identity(name),
        kind="section",
        label=name,
        order_key=name,
        parent_identity=parent,
        text_payload=text,
    )


def test_population_is_conserved_and_checker_is_independent() -> None:
    profile = CNFProfile.conservative()
    parent = _identity("parent")
    units = (
        CNFStateUnit.build(
            identity=parent,
            kind="section",
            label="1",
            order_key="001",
            text_payload="parent",
        ),
        CNFStateUnit.build(
            identity=_identity("child"),
            kind="subsection",
            label="1",
            order_key="001",
            parent_identity=parent.key(),
            text_payload="child",
        ),
    )
    selected = _selected(units, profile=profile)
    projection = project_selected_state(selected, profile)

    assert projection.status == CNFStatus.COMPLETE.value
    assert projection.cnf_root() is not None
    assert len(projection.dispositions) == len(units)
    assert Counter(record.input_unit_hash for record in projection.dispositions) == Counter(
        unit.input_unit_hash() for unit in units
    )
    assert {record.disposition for record in projection.dispositions} == {CNFDisposition.RETAINED.value}
    report = check_cnf_projection(projection, selected, profile)
    assert report.valid()
    assert report.status == "valid"

    reordered = _selected(tuple(reversed(units)), profile=profile)
    reordered_projection = project_selected_state(reordered, profile)
    assert reordered_projection.account.account_root == projection.account.account_root
    assert reordered_projection.cnf_root() == projection.cnf_root()


def test_checker_report_commitment_rejects_post_construction_status_tamper() -> None:
    """A stale local checker report cannot become a positive result."""

    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    projection = project_selected_state(selected, profile)
    report = check_cnf_projection(projection, selected, profile)

    assert report.valid()
    assert report.result_root_matches_body()
    object.__setattr__(report, "status", CNFCheckStatus.INVALID.value)

    assert report.result_root_matches_body() is False
    assert report.valid() is False


def test_checker_conserves_witness_residual_and_output_ownership() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1", text="line\r\n"),), profile=profile)
    projection = project_selected_state(selected, profile)
    assert len(projection.witnesses) == 1
    assert projection.dispositions[0].witness_ids

    forged_witness = replace(
        projection.witnesses[0],
        input_unit_hash=leaf_hash("test.cnf.forged", {"row": "witness"}),
    )
    witness_report = check_cnf_projection(
        replace(projection, witnesses=(forged_witness,)), selected, profile
    )
    assert not witness_report.valid()
    witness_codes = {item.code for item in witness_report.issues}
    assert {
        "CNF.DISPOSITION_WITNESS_REFERENCE_MISMATCH",
        "CNF.WITNESS_OWNERSHIP_MISMATCH",
    } <= witness_codes

    forged_residual = CNFResidual(
        code="CNF.EXPLICIT_BLOCK",
        input_unit_hash=leaf_hash("test.cnf.forged", {"row": "residual"}),
        identity_key=None,
        detail="unowned residual fixture",
    )
    residual_report = check_cnf_projection(
        replace(projection, residuals=(forged_residual,)), selected, profile
    )
    assert not residual_report.valid()
    residual_codes = {item.code for item in residual_report.issues}
    assert {
        "CNF.RESIDUAL_OWNERSHIP_MISMATCH",
        "CNF.COMPLETE_WITH_RESIDUAL",
    } <= residual_codes

    forged_output = replace(
        projection.projected_units[0],
        source_unit_hash=leaf_hash("test.cnf.forged", {"row": "output"}),
    )
    output_report = check_cnf_projection(
        replace(projection, projected_units=(forged_output,)), selected, profile
    )
    assert not output_report.valid()
    assert "CNF.OUTPUT_OWNERSHIP_MISMATCH" in {
        item.code for item in output_report.issues
    }


def test_strict_blocked_projection_retains_conserving_account() -> None:
    profile = CNFProfile.conservative()
    selected = _selected(
        (
            CNFStateUnit.build(
                identity=_identity("unknown"),
                kind="unowned-kind",
                label="1",
                order_key="1",
            ),
        ),
        profile=profile,
    )
    projection = project_selected_state(selected, profile, strict=True)

    assert projection.strict is True
    assert projection.status == CNFStatus.BLOCKED.value
    assert projection.cnf_root() is None
    assert projection.account.account_root.startswith("sha256:")
    report = check_cnf_projection(projection, selected, profile)
    assert report.valid() and report.blocked()
    assert projection.replay_authorized is False


def test_encoding_normalization_is_witnessed_without_prose_reinterpretation() -> None:
    profile = CNFProfile.conservative()
    source_marker = "Duty? raw source prose stays payload.\r\n"
    selected = _selected((_unit("1", text=source_marker),), profile=profile)
    projection = project_selected_state(selected, profile)

    assert projection.status == CNFStatus.COMPLETE.value
    assert projection.dispositions[0].disposition == CNFDisposition.NORMALIZED.value
    assert len(projection.witnesses) == 1
    assert projection.projected_units[0].text_payload == "Duty? raw source prose stays payload.\n"
    wire = projection.to_canonical_dict()
    assert "raw_text" not in wire
    assert "source prose" in projection.projected_units[0].text_payload


def test_missing_and_duplicate_intrinsic_identity_block_and_remain_accounted() -> None:
    profile = CNFProfile.conservative()
    duplicate = _identity("duplicate")
    units = (
        CNFStateUnit.build(identity=duplicate, kind="section", label="1", order_key="1"),
        CNFStateUnit.build(identity=duplicate, kind="section", label="2", order_key="2"),
        CNFStateUnit.build(identity=None, kind="section", label="3", order_key="3"),
    )
    selected = _selected(units, profile=profile)
    projection = project_selected_state(selected, profile, strict=True)

    assert projection.status == CNFStatus.BLOCKED.value
    assert projection.cnf_root() is None
    assert [record.disposition for record in projection.dispositions] == [
        CNFDisposition.BLOCKED.value,
        CNFDisposition.BLOCKED.value,
        CNFDisposition.BLOCKED.value,
    ]
    codes = {residual.code for residual in projection.residuals}
    assert "CNF.DUPLICATE_INTRINSIC_IDENTITY" in codes
    assert "CNF.MISSING_INTRINSIC_IDENTITY" in codes
    report = check_cnf_projection(projection, selected, profile)
    assert report.valid() and report.blocked()


def test_profile_and_context_mismatch_are_blocking_not_fallback_selection() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)

    other_profile = CNFProfile.conservative(profile_id="lawvm.cnf.other.v0")
    profile_projection = project_selected_state(selected, other_profile)
    assert profile_projection.status == CNFStatus.BLOCKED.value
    assert profile_projection.cnf_root() is None
    assert "CNF.PROFILE_MISMATCH" in {item.code for item in profile_projection.residuals}

    other_context = _context(as_of="2025-01-01")
    context_projection = project_selected_state(selected, profile, expected_context=other_context)
    assert context_projection.status == CNFStatus.BLOCKED.value
    assert context_projection.cnf_root() is None
    assert "CNF.CONTEXT_MISMATCH" in {item.code for item in context_projection.residuals}


def test_unknown_kind_and_extension_default_to_blocking_residuals() -> None:
    profile = CNFProfile.conservative()
    selected = _selected(
        (
            CNFStateUnit.build(
                identity=_identity("unknown"),
                kind="unowned_kind",
                label="1",
                order_key="1",
                extensions=(),
            ),
            CNFStateUnit.build(
                identity=_identity("extension"),
                kind="section",
                label="2",
                order_key="2",
                extensions=(
                    # A typed but unowned extension is still blocking in v0.
                    CNFExtension(kind="future_facet", value={"value": "unknown"}),
                ),
            ),
        ),
        profile=profile,
    )
    projection = project_selected_state(selected, profile)
    assert projection.status == CNFStatus.BLOCKED.value
    assert projection.cnf_root() is None
    codes = {item.code for item in projection.residuals}
    assert "CNF.UNKNOWN_NODE_KIND" in codes
    assert "CNF.UNKNOWN_EXTENSION" in codes


def test_semantic_rows_reject_lookalike_facet_attribute_and_extension_carriers() -> None:
    profile = CNFProfile.conservative()
    with pytest.raises(CNFError, match="facets must contain exact CNFFacet"):
        CNFStateUnit.build(
            identity=_identity("bad-facet"),
            kind="section",
            label="1",
            order_key="1",
            facets=cast(tuple[CNFFacet, ...], (object(),)),
        )
    with pytest.raises(CNFError, match="attributes must contain exact CNFAttribute"):
        CNFStateUnit.build(
            identity=_identity("bad-attribute"),
            kind="section",
            label="1",
            order_key="1",
            attributes=cast(tuple[CNFAttribute, ...], (object(),)),
        )
    with pytest.raises(CNFError, match="extensions must contain exact CNFExtension"):
        CNFStateUnit.build(
            identity=_identity("bad-extension"),
            kind="section",
            label="1",
            order_key="1",
            extensions=cast(tuple[CNFExtension, ...], (object(),)),
        )


def test_mapping_attribute_order_is_canonical_at_facet_unit_and_root_levels() -> None:
    first = {"zeta": "z", "alpha": "a"}
    second = {"alpha": "a", "zeta": "z"}

    facet_a = CNFFacet.build("heading", attributes=first)
    facet_b = CNFFacet.build("heading", attributes=second)
    assert facet_a.to_canonical_dict() == facet_b.to_canonical_dict()

    unit_a = CNFStateUnit.build(
        identity=_identity("mapping"),
        kind="section",
        label="1",
        order_key="1",
        attributes=first,
        facets=(facet_a,),
    )
    unit_b = CNFStateUnit.build(
        identity=_identity("mapping"),
        kind="section",
        label="1",
        order_key="1",
        attributes=second,
        facets=(facet_b,),
    )
    assert unit_a.to_canonical_dict() == unit_b.to_canonical_dict()
    assert unit_a.input_unit_hash() == unit_b.input_unit_hash()

    profile = CNFProfile.conservative()
    projection_a = project_selected_state(_selected((unit_a,), profile=profile), profile)
    projection_b = project_selected_state(_selected((unit_b,), profile=profile), profile)
    assert projection_a.account.account_root == projection_b.account.account_root
    assert projection_a.cnf_root() == projection_b.cnf_root()


def test_emitted_status_and_disposition_vocabularies_are_closed() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    projection = project_selected_state(selected, profile)

    with pytest.raises(CNFError, match="projection.status"):
        replace(projection, status="future")
    with pytest.raises(CNFError, match="account.status"):
        replace(projection.account, status="future")
    with pytest.raises(CNFError, match="disposition.disposition"):
        replace(projection.dispositions[0], disposition="future")
    with pytest.raises(CNFError, match="check.status"):
        CNFCheckReport(status="future", issues=(), recomputed_account_root=projection.account.account_root)


def test_checker_binds_disposition_identity_and_status_to_selected_unit() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    projection = project_selected_state(selected, profile)

    forged_identity = replace(
        projection.dispositions[0],
        identity_key="entity:forged@inc-1",
    )
    identity_report = check_cnf_projection(
        replace(projection, dispositions=(forged_identity,)), selected, profile
    )
    assert not identity_report.valid()
    assert "CNF.DISPOSITION_IDENTITY_MISMATCH" in {
        item.code for item in identity_report.issues
    }

    forged_status = replace(
        projection.dispositions[0],
        disposition=CNFDisposition.NORMALIZED.value,
    )
    status_report = check_cnf_projection(
        replace(projection, dispositions=(forged_status,)), selected, profile
    )
    assert not status_report.valid()
    assert "CNF.DISPOSITION_STATUS_MISMATCH" in {
        item.code for item in status_report.issues
    }


def test_checker_rederives_output_payload_parent_and_order() -> None:
    profile = CNFProfile.conservative()
    parent = _identity("parent")
    selected = _selected(
        (
            CNFStateUnit.build(
                identity=parent,
                kind="section",
                label="1",
                order_key="001",
                text_payload="parent",
            ),
            CNFStateUnit.build(
                identity=_identity("child"),
                kind="subsection",
                label="1",
                order_key="001",
                parent_identity=parent.key(),
                text_payload="child",
            ),
        ),
        profile=profile,
    )
    projection = project_selected_state(selected, profile)
    child = next(
        unit for unit in projection.projected_units if unit.identity.key() == "entity:child@inc-1"
    )

    forged_payload = replace(child, text_payload="forged")
    payload_report = check_cnf_projection(
        replace(
            projection,
            projected_units=tuple(
                forged_payload if unit is child else unit
                for unit in projection.projected_units
            ),
        ),
        selected,
        profile,
    )
    assert not payload_report.valid()
    assert "CNF.PAYLOAD_REDERIVATION_MISMATCH" in {
        item.code for item in payload_report.issues
    }

    forged_parent = replace(child, parent_identity="entity:missing@inc-1")
    parent_report = check_cnf_projection(
        replace(
            projection,
            projected_units=tuple(
                forged_parent if unit is child else unit
                for unit in projection.projected_units
            ),
        ),
        selected,
        profile,
    )
    assert not parent_report.valid()
    assert "CNF.PARENT_REFERENCE_MISMATCH" in {
        item.code for item in parent_report.issues
    }

    order_report = check_cnf_projection(
        replace(projection, projected_units=tuple(reversed(projection.projected_units))),
        selected,
        profile,
    )
    assert not order_report.valid()
    assert "CNF.OUTPUT_ORDER_MISMATCH" in {
        item.code for item in order_report.issues
    }


def test_explicit_directives_require_profile_admission_and_cannot_hide_children() -> None:
    base = CNFProfile.conservative()
    denied = _selected(
        (
            CNFStateUnit.build(
                identity=_identity("wrapper"),
                kind="body",
                label="body",
                order_key="1",
                requested_disposition=CNFDisposition.EXPLICITLY_ELIDED.value,
                disposition_rule_id="cnf.foundation.explicit_elision.v0",
            ),
        ),
        profile=base,
    )
    denied_projection = project_selected_state(denied, base)
    assert denied_projection.status == CNFStatus.BLOCKED.value
    assert "CNF.PROFILE_RULE_NOT_ADMITTED" in {item.code for item in denied_projection.residuals}

    admitted = base.with_admitted_directives()
    wrapper = _identity("wrapper")
    selected = _selected(
        (
            CNFStateUnit.build(
                identity=wrapper,
                kind="body",
                label="body",
                order_key="1",
                requested_disposition=CNFDisposition.EXPLICITLY_ELIDED.value,
                disposition_rule_id="cnf.foundation.explicit_elision.v0",
            ),
            CNFStateUnit.build(
                identity=_identity("child"),
                kind="section",
                label="1",
                order_key="1",
                parent_identity=wrapper.key(),
            ),
        ),
        profile=admitted,
    )
    projection = project_selected_state(selected, admitted)
    assert projection.status == CNFStatus.BLOCKED.value
    assert "CNF.DIRECTIVE_HAS_CHILDREN" in {item.code for item in projection.residuals}


def test_projection_has_no_authority_and_checker_catches_account_tampering() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    projection = project_selected_state(selected, profile)
    assert projection.replay_authorized is False
    assert projection.account.authority == "projection_only"
    assert projection.predecessor is None

    tampered_account = replace(
        projection.account,
        output_population_root=leaf_hash("test.tampered", {"root": "wrong"}),
    )
    tampered = replace(projection, account=tampered_account)
    report = check_cnf_projection(tampered, selected, profile)
    assert not report.valid()
    assert "CNF.ACCOUNT_ROOT_MISMATCH" in {item.code for item in report.issues}
    with pytest.raises(CNFError, match="permanently false"):
        replace(projection, replay_authorized=True)


def test_checker_rejects_lookalike_root_carriers_before_rederivation() -> None:
    """The production checker must not consume subclass-overridden roots."""

    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    projection = project_selected_state(selected, profile)

    class LookalikeProjection(CNFProjection):
        @property
        def account_root(self) -> str:
            return leaf_hash("test.stale.account", {"root": "stale"})

    class LookalikeSelectedState(CNFSelectedState):
        def selected_state_root(self) -> str:
            return leaf_hash("test.stale.selected", {"root": "stale"})

    class LookalikeProfile(CNFProfile):
        def profile_root(self) -> str:
            return leaf_hash("test.stale.profile", {"root": "stale"})

    lookalike_projection = LookalikeProjection(
        status=projection.status,
        selected_state_root=projection.selected_state_root,
        context_root=projection.context_root,
        profile_root=projection.profile_root,
        projected_units=projection.projected_units,
        dispositions=projection.dispositions,
        witnesses=projection.witnesses,
        residuals=projection.residuals,
        account=projection.account,
        strict=projection.strict,
        predecessor=projection.predecessor,
        replay_authorized=projection.replay_authorized,
    )
    lookalike_selected = LookalikeSelectedState(
        context=selected.context,
        context_root=selected.context_root,
        profile_id=selected.profile_id,
        profile_root=selected.profile_root,
        legal_state_root=selected.legal_state_root,
        units=selected.units,
    )
    lookalike_profile = LookalikeProfile(
        profile_id=profile.profile_id,
        version=profile.version,
        supported_kinds=profile.supported_kinds,
        supported_facets=profile.supported_facets,
        supported_attributes=profile.supported_attributes,
        admitted_rule_ids=profile.admitted_rule_ids,
        normalize_nfc=profile.normalize_nfc,
        normalize_line_endings=profile.normalize_line_endings,
    )

    with pytest.raises(CNFError, match="projection must be exactly CNFProjection"):
        check_cnf_projection(cast(CNFProjection, lookalike_projection), selected, profile)
    with pytest.raises(CNFError, match="selected_state must be exactly CNFSelectedState"):
        check_cnf_projection(projection, cast(CNFSelectedState, lookalike_selected), profile)
    with pytest.raises(CNFError, match="profile must be exactly CNFProfile"):
        check_cnf_projection(projection, selected, cast(CNFProfile, lookalike_profile))


def test_cnf_nested_carriers_reject_subclasses_at_construction() -> None:
    """Nested roots cannot be overridden by a subclass after the top-level check."""

    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    projection = project_selected_state(selected, profile)

    class LookalikeIdentity(CNFIntrinsicIdentity):
        def key(self) -> str:
            return "forged@identity"

    with pytest.raises(CNFError, match="exactly CNFIntrinsicIdentity"):
        CNFStateUnit.build(
            identity=cast(CNFIntrinsicIdentity, LookalikeIdentity("entity:one", "inc-1")),
            kind="section",
            label="1",
            order_key="1",
        )

    class LookalikeAccount(CNFAccount):
        pass

    lookalike_account = LookalikeAccount(
        status=projection.account.status,
        selected_state_root=projection.account.selected_state_root,
        context_root=projection.account.context_root,
        profile_root=projection.account.profile_root,
        input_population_root=projection.account.input_population_root,
        output_population_root=projection.account.output_population_root,
        coverage_root=projection.account.coverage_root,
        witness_root=projection.account.witness_root,
        residual_root=projection.account.residual_root,
        cnf_root=projection.account.cnf_root,
        strict=projection.account.strict,
        predecessor_commitment=projection.account.predecessor_commitment,
        authority=projection.account.authority,
    )
    with pytest.raises(CNFError, match="exactly CNFAccount"):
        replace(projection, account=lookalike_account)


def test_ctsf_is_only_shadow_evidence_and_never_authority() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    shadow = CNFPredecessorEvidence(
        shadow_root=leaf_hash("test.ctsf.shadow", {"state": "same"}),
        residual_root=leaf_hash("test.ctsf.residual", {"count": 0}),
        observation_root=leaf_hash("test.ctsf.observation", {"count": 1}),
    )
    projection = project_selected_state(selected, profile, predecessor=shadow)
    assert projection.status == CNFStatus.COMPLETE.value
    assert projection.account.predecessor_commitment == shadow.commitment()
    assert projection.replay_authorized is False
    assert projection.account.authority == "projection_only"


def test_single_constructive_entrypoint_guard_and_v0_schema() -> None:
    root = Path(__file__).parents[1] / "src" / "lawvm"
    candidates: list[str] = []
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.AnnAssign) or not isinstance(node.target, ast.Name):
                continue
            if node.target.id != "CNF_CONSTRUCTIVE_ENTRYPOINT":
                continue
            if isinstance(node.value, ast.Constant) and node.value.value is True:
                candidates.append(str(path.relative_to(root)))
    assert candidates == ["core/cnf_foundation.py"]


def test_one_sided_snapshot_diagnostic_is_non_authorizing_and_total() -> None:
    profile = CNFProfile.conservative()
    selected = _selected(
        (
            _unit("parent", text="parent\r\n"),
            _unit("child", parent=_identity("parent").key(), text="child"),
        ),
        profile=profile,
    )

    diagnostic = diagnose_cnf_one_sided_snapshot(selected, profile, strict=True)

    assert diagnostic.status is CNFOneSidedDiagnosticStatus.COMPLETE
    assert diagnostic.entity_continuity == "not_computed"
    assert diagnostic.population.input_units == 2
    assert diagnostic.population.output_units == 2
    assert diagnostic.population.normalized_units == 1
    assert diagnostic.population.retained_units == 1
    assert diagnostic.population.blocked_units == 0
    assert diagnostic.population.witness_count == 1
    assert diagnostic.population.residual_count == 0
    assert diagnostic.residual_ids == ()
    assert diagnostic.strict is True
    assert diagnostic.authorizes_mutation is False
    assert diagnostic.replay_authorized is False
    assert diagnostic.grants_execution_permit is False
    assert diagnostic.to_canonical_dict()["authority"] == "diagnostic_only"


def test_one_sided_diagnostic_is_idempotent_and_order_independent() -> None:
    profile = CNFProfile.conservative()
    units = (_unit("a", text="A"), _unit("b", text="B"))
    first = diagnose_cnf_one_sided_snapshot(_selected(units, profile=profile), profile)
    repeated = diagnose_cnf_one_sided_snapshot(_selected(units, profile=profile), profile)
    reordered = diagnose_cnf_one_sided_snapshot(
        _selected(tuple(reversed(units)), profile=profile), profile
    )

    assert repeated.diagnostic_root == first.diagnostic_root
    assert reordered.diagnostic_root == first.diagnostic_root
    assert reordered.population == first.population
    # The public carrier has no pairwise/partner field that could influence
    # this one-sided result.
    assert "comparison" not in first.to_canonical_dict()
    assert "oracle" not in first.to_canonical_dict()


def test_one_sided_diagnostic_retains_context_tamper_as_mismatch() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    forged = replace(
        selected,
        context_root=leaf_hash("test.cnf.forged_context", {"context": "changed"}),
    )

    diagnostic = diagnose_cnf_one_sided_snapshot(forged, profile)

    assert diagnostic.status is CNFOneSidedDiagnosticStatus.BLOCKED
    assert "CNF.CONTEXT_MISMATCH" in diagnostic.residual_codes
    assert diagnostic.residual_ids
    assert diagnostic.entity_continuity == "not_computed"
    assert diagnostic.replay_authorized is False


def test_one_sided_diagnostic_never_invents_identity_or_leaks_text() -> None:
    profile = CNFProfile.conservative()
    marker = "synthetic-marker-must-stay-in-the-owned-projection"
    selected = _selected(
        (
            CNFStateUnit.build(
                identity=None,
                kind="section",
                label="1",
                order_key="1",
                text_payload=marker,
            ),
        ),
        profile=profile,
    )

    diagnostic = diagnose_cnf_one_sided_snapshot(selected, profile)
    rendered = json.dumps(diagnostic.to_canonical_dict(), sort_keys=True)

    assert diagnostic.status is CNFOneSidedDiagnosticStatus.BLOCKED
    assert diagnostic.population.input_units == 1
    assert diagnostic.population.blocked_units == 1
    assert diagnostic.entity_continuity == "not_computed"
    assert "CNF.MISSING_INTRINSIC_IDENTITY" in {
        residual.code
        for residual in project_selected_state(selected, profile).residuals
    }
    assert diagnostic.residual_ids
    assert marker not in rendered
    assert "identity_continuity" not in rendered
    assert diagnostic.authorizes_mutation is False


def test_one_sided_diagnostic_projection_rejects_forged_subclass() -> None:
    profile = CNFProfile.conservative()
    selected = _selected((_unit("1"),), profile=profile)
    projection = project_selected_state(selected, profile)

    class LookalikeProjection(CNFProjection):
        pass

    forged = LookalikeProjection(
        status=projection.status,
        selected_state_root=projection.selected_state_root,
        context_root=projection.context_root,
        profile_root=projection.profile_root,
        projected_units=projection.projected_units,
        dispositions=projection.dispositions,
        witnesses=projection.witnesses,
        residuals=projection.residuals,
        account=projection.account,
        strict=projection.strict,
        predecessor=projection.predecessor,
        replay_authorized=False,
    )
    with pytest.raises(CNFOneSidedDiagnosticError, match="exactly CNFProjection"):
        diagnose_cnf_one_sided_projection(forged, selected, profile)
