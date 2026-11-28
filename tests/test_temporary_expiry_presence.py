"""Synthetic tests for the typed temporary-expiry presence account."""

from dataclasses import replace
from typing import Literal

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, ProvisionTimeline, ProvisionVersion
from lawvm.core.provenance import MigrationEvent, OperationSource
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.temporary_expiry_presence_checker import (
    check_temporary_expiry_presence_account,
)
from lawvm.core.temporary_expiry_presence import (
    TemporaryExpiryCandidate,
    TemporaryExpiryPresenceResidualCode,
    TemporaryExpiryPresenceSubject,
    build_temporary_expiry_presence_account,
)
from lawvm.core.timeline import materialize_pit_ex
from lawvm.substrate.roots import leaf_hash, seq_root

def _source(statute_id: str) -> OperationSource:
    return OperationSource(
        statute_id=statute_id,
        enacted="2020-01-01",
        effective="2020-01-01",
    )


def _version(
    address: LegalAddress,
    *,
    source: OperationSource | None,
    variant_kind: Literal["permanent", "temporary"] = "temporary",
    expires: str = "2023-01-01",
    text: str = "temporary text",
) -> ProvisionVersion:
    kind, label = address.path[-1]
    return ProvisionVersion(
        effective="2020-01-01",
        enacted="2020-01-01",
        expires=expires,
        variant_kind=variant_kind,
        content=IRNode(kind=IRNodeKind(kind), label=label, text=text),
        source=source,
    )


def _empty_base() -> IRStatute:
    return IRStatute(
        statute_id="synthetic/expiry",
        title="Synthetic expiry",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def _subject(*, work_id: str = "synthetic/expiry") -> TemporaryExpiryPresenceSubject:
    return TemporaryExpiryPresenceSubject(
        work_id=work_id,
        as_of="2023-01-02",
        expiry_horizon="2023-01-02",
        query_type="governing",
        territory=None,
    )


def test_expired_temporary_provision_is_accounted_by_full_materialization_path() -> None:
    address = LegalAddress(path=(("section", "9"),))
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(_version(address, source=_source("2021/1015")),),
        )
    }

    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())

    assert result.materialization_status == "materialized"
    account = result.temporary_expiry_presence_account
    assert account is not None
    assert account.complete()
    assert tuple(row.address for row in account.rows) == (address,)
    assert [tomb.disposition for tomb in result.tombstones] == ["temporary_expiry"]
    assert result.tombstones[0].source_statute == "2021/1015"
    checked = check_temporary_expiry_presence_account(
        account,
        subject=_subject(),
        timelines=timelines,
        materialized=result.statute,
    )
    assert checked.valid, checked.issue_codes


def test_permanent_version_beneath_expired_temporary_is_a_negative_witness() -> None:
    address = LegalAddress(path=(("section", "9"),))
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(
                _version(
                    address,
                    source=_source("2000/1"),
                    variant_kind="permanent",
                    expires="",
                    text="permanent fallback",
                ),
                _version(address, source=_source("2021/1015")),
            ),
        )
    }

    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())

    assert result.materialization_status == "materialized"
    assert result.tombstones == ()
    assert "permanent fallback" in result.statute.body.children[0].text


def test_checker_uses_exact_root_not_same_label() -> None:
    address = LegalAddress(path=(("section", "9"),))
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(_version(address, source=_source("2021/1015")),),
        )
    }
    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())
    account = result.temporary_expiry_presence_account
    assert account is not None and account.complete()
    tampered_row = replace(
        account.rows[0],
        address=LegalAddress(path=address.path, root="supplements"),
    )
    tampered = replace(account, rows=(tampered_row,))

    checked = check_temporary_expiry_presence_account(
        tampered,
        subject=_subject(),
        timelines=timelines,
        materialized=result.statute,
    )

    assert not checked.valid
    assert "row_population_mismatch" in checked.issue_codes


def test_unsourced_expiry_fails_closed_on_full_materialization_path() -> None:
    address = LegalAddress(path=(("section", "9"),))
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(_version(address, source=None),),
        )
    }

    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())

    assert result.materialization_status == "degraded_timeline_issues"
    assert any(
        issue.kind == "temporary_expiry_presence_account_invalid"
        for issue in result.issues
    )
    assert result.tombstones == ()
    assert result.temporary_expiry_presence_account is not None
    assert not result.temporary_expiry_presence_account.complete()


def test_account_subject_and_sealed_root_tampering_is_rejected() -> None:
    address = LegalAddress(path=(("section", "9"),))
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(_version(address, source=_source("2021/1015")),),
        )
    }
    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())
    account = result.temporary_expiry_presence_account
    assert account is not None and account.complete()

    tampered = replace(account, work_id="wrong/work", as_of="2024-01-02")
    checked = check_temporary_expiry_presence_account(
        tampered,
        subject=_subject(),
        timelines=timelines,
        materialized=result.statute,
    )

    assert not checked.valid
    assert "account_subject_mismatch" in checked.issue_codes
    assert "account_root_mismatch" in checked.issue_codes
    assert checked.projectable_row_ids == ()


def test_subject_guard_is_live_through_materialization(monkeypatch) -> None:
    import lawvm.core.timeline as timeline_module

    address = LegalAddress(path=(("section", "9"),))
    timelines = {
        address: ProvisionTimeline(
            address=address,
            versions=(_version(address, source=_source("2021/1015")),),
        )
    }
    original_checker = timeline_module.check_temporary_expiry_presence_account

    def tampering_checker(account, **kwargs):
        return original_checker(replace(account, work_id="wrong/work"), **kwargs)

    monkeypatch.setattr(
        timeline_module,
        "check_temporary_expiry_presence_account",
        tampering_checker,
    )
    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())

    assert result.materialization_status == "degraded_timeline_issues"
    assert any(
        issue.kind == "temporary_expiry_presence_account_invalid"
        for issue in result.issues
    )
    assert result.tombstones == ()


def test_checker_inventory_keeps_supplements_root_distinct() -> None:
    address = LegalAddress(
        path=(("schedule", "1"), ("section", "9")),
        root="supplements",
    )
    version = _version(address, source=_source("2021/1015"))
    timelines = {
        address: ProvisionTimeline(address=address, versions=(version,))
    }
    account = build_temporary_expiry_presence_account(
        work_id="synthetic/expiry",
        as_of="2023-01-02",
        expiry_horizon="2023-01-02",
        query_type="governing",
        territory=None,
        candidates=(
            TemporaryExpiryCandidate(
                source_address=address,
                projected_address=address,
                version=version,
            ),
        ),
        active={},
        active_versions={},
        already_tombstoned=(),
    )
    materialized = IRStatute(
        statute_id="synthetic/expiry",
        title="Synthetic expiry",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(
                    IRNode(kind=IRNodeKind.SECTION, label="9", text="still present"),
                ),
            ),
        ),
        metadata={"materialized_as_of": "2023-01-02"},
    )
    checked = check_temporary_expiry_presence_account(
        account,
        subject=_subject(),
        timelines=timelines,
        materialized=materialized,
    )

    assert not checked.valid
    assert "temporary_expiry_address_still_present" in checked.issue_codes
    assert checked.projectable_row_ids == ()


def test_rootless_supplement_parent_suppresses_expired_child_consistently() -> None:
    parent = LegalAddress(
        path=(("schedule", "1"), ("section", "9")),
    )
    child = LegalAddress(
        path=(("schedule", "1"), ("section", "9"), ("paragraph", "1")),
    )
    timelines = {
        parent: ProvisionTimeline(
            address=parent,
            versions=(_version(parent, source=_source("2021/1015")),),
        ),
        child: ProvisionTimeline(
            address=child,
            versions=(_version(child, source=_source("2021/1015")),),
        ),
    }
    base = IRStatute(
        statute_id="synthetic/expiry",
        title="Synthetic expiry",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(
            IRNode(
                kind=IRNodeKind.SCHEDULE,
                label="1",
                children=(IRNode(kind=IRNodeKind.SECTION, label="8", text="base"),),
            ),
        ),
    )

    result = materialize_pit_ex(timelines, "2023-01-02", base=base)
    account = result.temporary_expiry_presence_account
    assert account is not None
    assert len(account.rows) == 1
    # The timeline key is rootless. Kind is not a compartment, so expiry
    # accounting must not retarget that key onto the supplements root.
    assert account.rows[0].address.root is None
    assert account.rows[0].address.path == parent.path
    checked = check_temporary_expiry_presence_account(
        account,
        subject=_subject(),
        timelines=timelines,
        materialized=result.statute,
    )

    assert checked.valid, checked.issue_codes
    assert checked.projectable_row_ids == tuple(row.row_id for row in account.rows)


def test_same_kind_body_and_supplement_keep_exact_expiry_compartments() -> None:
    """A shared node kind must not move a body expiry into the supplements root."""

    body_address = LegalAddress(path=(("section", "9"),))
    supplement_address = LegalAddress(
        path=(("section", "9"),),
        root="supplements",
    )
    timelines = {
        body_address: ProvisionTimeline(
            address=body_address,
            versions=(_version(body_address, source=_source("2021/1015"), text="body temporary"),),
        ),
        supplement_address: ProvisionTimeline(
            address=supplement_address,
            versions=(
                _version(
                    supplement_address,
                    source=_source("2021/1016"),
                    text="supplement temporary",
                ),
            ),
        ),
    }
    base = IRStatute(
        statute_id="synthetic/expiry",
        title="Synthetic expiry",
        body=IRNode(kind=IRNodeKind.BODY),
        supplements=(IRNode(kind=IRNodeKind.SECTION, label="8", text="other supplement"),),
    )

    result = materialize_pit_ex(timelines, "2023-01-02", base=base)
    account = result.temporary_expiry_presence_account
    assert account is not None and account.complete()
    assert {row.address for row in account.rows} == {body_address, supplement_address}
    assert result.materialization_status == "materialized"
    checked = check_temporary_expiry_presence_account(
        account,
        subject=_subject(),
        timelines=timelines,
        materialized=result.statute,
    )
    assert checked.valid, checked.issue_codes
    assert {tomb.address for tomb in result.tombstones} == {body_address, supplement_address}


def test_unrelated_residual_does_not_hide_an_independently_closed_row() -> None:
    good_address = LegalAddress(path=(("section", "9"),))
    bad_address = LegalAddress(path=(("section", "10"),))
    timelines = {
        good_address: ProvisionTimeline(
            address=good_address,
            versions=(_version(good_address, source=_source("2021/1015")),),
        ),
        bad_address: ProvisionTimeline(
            address=bad_address,
            versions=(_version(bad_address, source=None),),
        ),
    }

    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())

    assert result.materialization_status == "degraded_timeline_issues"
    assert [tomb.address for tomb in result.tombstones] == [good_address]
    account = result.temporary_expiry_presence_account
    assert account is not None
    assert any(
        residual.code is TemporaryExpiryPresenceResidualCode.UNSOURCED_VERSION
        for residual in account.residuals
    )


def test_equal_rank_versions_with_different_provenance_remain_unresolved() -> None:
    address = LegalAddress(path=(("section", "9"),))
    first = _version(address, source=_source("2021/1015"), text="same")
    second = _version(address, source=_source("2021/1016"), text="same")
    account = build_temporary_expiry_presence_account(
        work_id="synthetic/expiry",
        as_of="2023-01-02",
        expiry_horizon="2023-01-02",
        query_type="governing",
        territory=None,
        candidates=(
            TemporaryExpiryCandidate(
                source_address=address,
                projected_address=address,
                version=first,
            ),
            TemporaryExpiryCandidate(
                source_address=address,
                projected_address=address,
                version=second,
            ),
        ),
        active={},
        active_versions={},
        already_tombstoned=(),
    )

    assert account.rows == ()
    assert any(
        residual.code is TemporaryExpiryPresenceResidualCode.VERSION_CONFLICT
        for residual in account.residuals
    )


def test_checker_blocks_child_projection_when_conflict_residual_is_omitted(monkeypatch) -> None:
    parent = LegalAddress(path=(("section", "9"),))
    child = LegalAddress(path=(("section", "9"), ("subsection", "1")))
    conflicting_first = _version(parent, source=_source("2021/1015"), text="first")
    conflicting_second = _version(parent, source=_source("2021/1016"), text="second")
    timelines = {
        parent: ProvisionTimeline(
            address=parent,
            versions=(conflicting_first, conflicting_second),
        ),
        child: ProvisionTimeline(
            address=child,
            versions=(_version(child, source=_source("2021/1017")),),
        ),
    }
    result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())
    account = result.temporary_expiry_presence_account
    assert account is not None
    assert account.rows and account.residuals
    assert result.tombstones == ()

    # Simulate a malicious producer that deletes the parent residual and
    # reseals the account.  The independent checker must retain the parent
    # conflict it derives from the typed timelines and block the child row.
    def remove_parent_residual(value):
        return replace(
            value,
            residuals=(),
            account_root=leaf_hash(
                "core.temporary_expiry_presence.account.v1",
                {
                    "schema": value.schema,
                    "work_id": value.work_id,
                    "as_of": value.as_of,
                    "expiry_horizon": value.expiry_horizon,
                    "query_type": value.query_type,
                    "territory": value.territory,
                    "rows_root": seq_root(
                        "core.temporary_expiry_presence.rows.v1",
                        [row.row_id for row in value.rows],
                    ),
                    "rows": tuple(row.to_wire() for row in value.rows),
                    "residuals": (),
                    "replay_authorized": False,
                },
            ),
        )

    tampered = remove_parent_residual(account)
    checked = check_temporary_expiry_presence_account(
        tampered,
        subject=_subject(),
        timelines=timelines,
        materialized=result.statute,
    )

    assert not checked.valid
    assert "temporary_expiry_version_conflict" in checked.issue_codes
    assert checked.projectable_row_ids == ()

    import lawvm.core.timeline as timeline_module

    original_checker = timeline_module.check_temporary_expiry_presence_account

    def tampering_checker(value, **kwargs):
        return original_checker(remove_parent_residual(value), **kwargs)

    monkeypatch.setattr(
        timeline_module,
        "check_temporary_expiry_presence_account",
        tampering_checker,
    )
    production_result = materialize_pit_ex(timelines, "2023-01-02", base=_empty_base())
    assert production_result.tombstones == ()


def test_migrated_conflict_residual_blocks_resealed_child_projection(monkeypatch) -> None:
    parent = LegalAddress(path=(("section", "9"),))
    child = LegalAddress(path=(("section", "9"), ("subsection", "1")))
    migration = MigrationEvent(
        event_id="mig:temporary-expiry:9-to-20",
        kind="renumber",
        from_address=parent,
        to_address=LegalAddress(path=(("section", "20"),)),
        effective="2022-01-01",
    )
    timelines = {
        parent: ProvisionTimeline(
            address=parent,
            versions=(
                _version(parent, source=_source("2021/1015"), text="first"),
                _version(parent, source=_source("2021/1016"), text="second"),
            ),
        ),
        child: ProvisionTimeline(
            address=child,
            versions=(_version(child, source=_source("2021/1017")),),
        ),
    }
    result = materialize_pit_ex(
        timelines,
        "2023-01-02",
        base=_empty_base(),
        migration_events=(migration,),
    )
    account = result.temporary_expiry_presence_account
    assert account is not None and account.rows and account.residuals
    assert account.residuals[0].address == LegalAddress(path=(("section", "20"),))

    import lawvm.core.timeline as timeline_module

    original_checker = timeline_module.check_temporary_expiry_presence_account

    def tampering_checker(value, **kwargs):
        resealed = replace(
            value,
            residuals=(),
            account_root=leaf_hash(
                "core.temporary_expiry_presence.account.v1",
                {
                    "schema": value.schema,
                    "work_id": value.work_id,
                    "as_of": value.as_of,
                    "expiry_horizon": value.expiry_horizon,
                    "query_type": value.query_type,
                    "territory": value.territory,
                    "rows_root": seq_root(
                        "core.temporary_expiry_presence.rows.v1",
                        [row.row_id for row in value.rows],
                    ),
                    "rows": tuple(row.to_wire() for row in value.rows),
                    "residuals": (),
                    "replay_authorized": False,
                },
            ),
        )
        return original_checker(resealed, **kwargs)

    monkeypatch.setattr(
        timeline_module,
        "check_temporary_expiry_presence_account",
        tampering_checker,
    )
    tampered_result = materialize_pit_ex(
        timelines,
        "2023-01-02",
        base=_empty_base(),
        migration_events=(migration,),
    )

    assert tampered_result.tombstones == ()
