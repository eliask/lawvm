"""Focused contracts for typed timeline applicability projection."""

from collections.abc import Sequence
from typing import cast

import pytest

from lawvm.core.ir import LegalAddress, ProvisionVersion, ScopePredicate
from lawvm.core.operation_calculus import (
    EffectIdentityBody,
    _applicability_projection as _operation_applicability_projection,
)
from lawvm.core.temporal import TemporalEvent, TemporalScope
from lawvm.core.timeline_occurrence import (
    _applicability_projection,
    _intrinsic_final_version_projection,
    _require_timeline_selected_operation_applicability_row,
    _timeline_input_temporal_event_projection,
    timeline_snapshot_ownership_key,
)


def test_applicability_projection_preserves_typed_scope_values() -> None:
    predicates = (
        ScopePredicate(
            dimension="territory",
            includes=frozenset({"FI", "SE"}),
        ),
    )

    assert _applicability_projection(predicates) == (
        ("territory", ("FI", "SE")),
    )


def test_applicability_projection_rejects_malformed_predicate() -> None:
    with pytest.raises(TypeError, match="ScopePredicate"):
        _applicability_projection(
            cast(Sequence[ScopePredicate], (object(),))
        )


def test_snapshot_ownership_key_discriminates_uncached_content() -> None:
    """An empty cached ``content_hash`` must not collapse distinct contents.

    Hand-built or retained carriers may omit the cached field; the ownership
    key then has to fall back to the canonical content hash so a same-rank
    tombstone and incoming snapshot do not collide into ``unresolved``.
    """
    from lawvm.core.ir import IRNode
    from lawvm.core.semantic_types import IRNodeKind

    address = LegalAddress(path=(("section", "2"),))
    effective = "2001-01-01"
    enacted = "2000-12-15"
    tombstone = ProvisionVersion(
        effective=effective,
        enacted=enacted,
        content=None,
        operation_sequence=3,
    )
    incoming = ProvisionVersion(
        effective=effective,
        enacted=enacted,
        operation_sequence=3,
        content=IRNode(
            kind=IRNodeKind.SECTION,
            label="2",
            text="incoming section",
        ),
    )

    assert tombstone.content_hash == incoming.content_hash == ""
    assert timeline_snapshot_ownership_key(
        address, tombstone
    ) != timeline_snapshot_ownership_key(address, incoming)


def test_operation_applicability_projection_uses_unicode_order_and_keeps_rows() -> None:
    predicates = (
        ScopePredicate(
            dimension="é",
            includes=frozenset({"z", "a"}),
        ),
        ScopePredicate(
            dimension="z",
            includes=frozenset({"é", "z"}),
        ),
        ScopePredicate(
            dimension="authority",
            includes=frozenset({"south", "north"}),
        ),
        ScopePredicate(
            dimension="z",
            includes=frozenset({"é", "z"}),
        ),
    )

    assert _operation_applicability_projection(predicates) == (
        ("authority", ("north", "south")),
        ("z", ("z", "é")),
        ("z", ("z", "é")),
        ("é", ("a", "z")),
    )


def test_intrinsic_final_version_applicability_preserves_source_order_and_multiplicity() -> None:
    predicates = (
        ScopePredicate(dimension="territory", includes=frozenset({"FI"})),
        ScopePredicate(
            dimension="authority",
            includes=frozenset({"z", "é"}),
        ),
        ScopePredicate(
            dimension="authority",
            includes=frozenset({"z", "é"}),
        ),
        ScopePredicate(dimension="alpha", includes=frozenset()),
    )

    projection = _intrinsic_final_version_projection(
        ProvisionVersion(
            effective="2025-01-01",
            applicability=predicates,
        )
    )

    assert projection["applicability"] == [
        ["territory", ["FI"]],
        ["authority", ["z", "é"]],
        ["authority", ["z", "é"]],
        ["alpha", []],
    ]


def test_temporal_event_projection_canonicalizes_includes_and_retains_predicate_order() -> None:
    event = TemporalEvent(
        event_id="applicability-temporal-event",
        kind="commence",
        scope=TemporalScope(
            target_statute="test/applicability",
            predicates=(
                ScopePredicate(
                    dimension="open",
                    includes=frozenset({"é", "z"}),
                ),
                ScopePredicate(
                    dimension="authority",
                    includes=frozenset({"z", "é"}),
                ),
            ),
        ),
        effective="2025-01-01",
    )

    projection = _timeline_input_temporal_event_projection(event)

    assert projection["scope"] == {
        "target_statute": "test/applicability",
        "exact_addresses": [],
        "address_prefixes": [],
        "predicates": [
            {"dimension": "open", "includes": ["z", "é"]},
            {"dimension": "authority", "includes": ["z", "é"]},
        ],
        "include_future_descendants": False,
    }


def _forged_scope_predicate(
    *, dimension: str, includes: frozenset[str] = frozenset()
) -> ScopePredicate:
    predicate = object.__new__(ScopePredicate)
    object.__setattr__(predicate, "dimension", dimension)
    object.__setattr__(predicate, "includes", includes)
    return predicate


def test_producer_applicability_projections_reject_empty_dimension() -> None:
    malformed = _forged_scope_predicate(dimension="")

    with pytest.raises(TypeError, match="non-empty"):
        _operation_applicability_projection((malformed,))
    with pytest.raises(TypeError, match="non-empty"):
        _intrinsic_final_version_projection(
            ProvisionVersion(
                effective="2025-01-01",
                applicability=(malformed,),
            )
        )


def test_temporal_event_projection_rejects_empty_dimension() -> None:
    event = TemporalEvent(
        event_id="empty-applicability-dimension",
        kind="commence",
        scope=TemporalScope(
            target_statute="test/applicability",
            predicates=(_forged_scope_predicate(dimension=""),),
        ),
        effective="2025-01-01",
    )

    with pytest.raises(TypeError, match="non-empty"):
        _timeline_input_temporal_event_projection(event)


def test_producer_applicability_projections_reject_empty_include_atom() -> None:
    malformed = _forged_scope_predicate(
        dimension="authority",
        includes=frozenset({""}),
    )

    with pytest.raises(TypeError, match="non-empty"):
        _operation_applicability_projection((malformed,))
    with pytest.raises(TypeError, match="non-empty"):
        _applicability_projection((malformed,))
    with pytest.raises(TypeError, match="non-empty"):
        _intrinsic_final_version_projection(
            ProvisionVersion(
                effective="2025-01-01",
                applicability=(malformed,),
            )
        )


def test_whitespace_only_include_atom_remains_valid_at_producer_copies() -> None:
    predicate = ScopePredicate(
        dimension="authority",
        includes=frozenset({"  "}),
    )

    assert _operation_applicability_projection((predicate,)) == (
        ("authority", ("  ",)),
    )
    assert _applicability_projection((predicate,)) == (
        ("authority", ("  ",)),
    )
    assert _require_timeline_selected_operation_applicability_row(
        {"dimension": "authority", "includes": ["  "]},
        index=0,
    ) == ("authority", ("  ",))


def test_temporal_and_selected_operation_rows_reject_empty_include_atom() -> None:
    predicate = _forged_scope_predicate(
        dimension="authority",
        includes=frozenset({""}),
    )
    event = TemporalEvent(
        event_id="empty-applicability-include",
        kind="commence",
        scope=TemporalScope(
            target_statute="test/applicability",
            predicates=(predicate,),
        ),
        effective="2025-01-01",
    )

    with pytest.raises(TypeError, match="non-empty"):
        _timeline_input_temporal_event_projection(event)
    with pytest.raises(TypeError, match="non-empty"):
        _require_timeline_selected_operation_applicability_row(
            {"dimension": "authority", "includes": [""]},
            index=0,
        )


def test_candidate_state_rejects_empty_applicability_include_atom() -> None:
    from lawvm.core.timeline_results import TimelineIssueCandidateStateCommitment

    root = "sha256:" + ("a" * 64)
    with pytest.raises(TypeError, match="non-empty"):
        TimelineIssueCandidateStateCommitment(
            source_statute="test/applicability",
            source_commitment=root,
            content_commitment=root,
            operation_sequence=0,
            expires="",
            applicability=(("authority", ("",)),),
            replay_origin_commitment=root,
            effective="2025-01-01",
            enacted="",
            variant_kind="permanent",
            state_commitment=root,
        )


def _effect_identity_body(
    applicability: tuple[tuple[str, tuple[str, ...]], ...],
) -> EffectIdentityBody:
    return EffectIdentityBody(
        action="replace",
        target=LegalAddress(path=(("section", "1"),)),
        payload_digest="",
        anchor=None,
        insert_order="",
        destination=None,
        move_destination=None,
        applicability=applicability,
        effective="2025-01-01",
        enacted="",
        expires="",
        expires_original="",
        commencement_source="",
        authority_layer="",
        legal_status="",
        branch_id="",
        scenario_id="",
        text_patch_digest="",
        text_split_digest="",
        range_migration_digest="",
        parameter_update_digest="",
    )


@pytest.mark.parametrize(
    "applicability",
    (
        (("authority", ("z", "z")),),
        (("authority", ("é", "z")),),
    ),
)
def test_effect_identity_body_rejects_noncanonical_applicability_rows(
    applicability: tuple[tuple[str, tuple[str, ...]], ...],
) -> None:
    with pytest.raises(ValueError, match="sorted and unique"):
        _effect_identity_body(applicability)


def test_effect_identity_body_rejects_empty_include_atom() -> None:
    with pytest.raises(TypeError, match="non-empty"):
        _effect_identity_body((("authority", ("",)),))


def test_effect_identity_body_rejects_reversed_applicability_population() -> None:
    with pytest.raises(ValueError, match="Python string/tuple order"):
        _effect_identity_body(
            (
                ("é", ()),
                ("z", ()),
            )
        )
