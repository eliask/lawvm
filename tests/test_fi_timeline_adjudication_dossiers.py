from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from lawvm.tools.fi_timeline_adjudication_dossiers import (
    FiTimelineDossierDisposition,
    FiTimelineDossierReviewStatus,
    build_fi_timeline_adjudication_dossiers,
    fi_timeline_adjudication_dossiers_root,
    load_fi_timeline_adjudication_dossiers,
)


_FIXTURE = Path(__file__).with_name("data") / "fi_timeline_adjudications_2026-08-12.json"


def test_gb6_fixture_builds_two_ordered_read_only_dossiers() -> None:
    dossiers = load_fi_timeline_adjudication_dossiers(_FIXTURE)

    assert tuple(item.statute_id for item in dossiers) == ("1990/1247", "2002/1126")
    assert all(item.valid for item in dossiers)
    assert all(item.classification is FiTimelineDossierDisposition.ORACLE_SUSPECT for item in dossiers)
    assert all(item.review_status is FiTimelineDossierReviewStatus.PENDING_REVIEW for item in dossiers)
    assert all(item.currentness_status == "not_computed" for item in dossiers)
    assert all(item.legal_effect_status == "not_computed" for item in dossiers)
    assert all(item.replay_authorized is False for item in dossiers)
    assert fi_timeline_adjudication_dossiers_root(dossiers).startswith("sha256:")


def test_gb6_dossier_population_is_permutation_invariant() -> None:
    dossiers = load_fi_timeline_adjudication_dossiers(_FIXTURE)
    assert fi_timeline_adjudication_dossiers_root(dossiers) == fi_timeline_adjudication_dossiers_root(
        tuple(reversed(dossiers))
    )


def test_gb6_unknown_or_duplicate_rows_are_not_silently_dropped() -> None:
    dossiers = load_fi_timeline_adjudication_dossiers(_FIXTURE)
    first = dossiers[0]
    row = {
        "statute_id": first.statute_id,
        "oracle_locator": first.oracle_locator,
        "oracle_version": first.oracle_version,
        "oracle_cutoff": first.oracle_cutoff,
        "oracle_manifestation_sha256": first.oracle_manifestation_sha256,
        "amendment_id": first.amendment_id,
        "amendment_effective": first.amendment_effective,
        "classification": first.classification.value,
        "subclassification": first.subclassification,
        "witness_test": first.witness_test,
        "replay_witness": first.replay_witness,
        "oracle_witness": first.oracle_witness,
        "unexpected": "must remain visible",
    }
    with pytest.raises(ValueError, match="unknown fields"):
        build_fi_timeline_adjudication_dossiers([row])
    with pytest.raises(ValueError, match="duplicate statute"):
        build_fi_timeline_adjudication_dossiers(
            [
                {
                    key: getattr(first, key)
                    if key != "classification"
                    else first.classification.value
                    for key in row
                    if key != "unexpected"
                },
                {
                    key: getattr(first, key)
                    if key != "classification"
                    else first.classification.value
                    for key in row
                    if key != "unexpected"
                },
            ]
        )


def test_gb6_dossier_identity_changes_on_witness_tamper_without_authority() -> None:
    dossier = load_fi_timeline_adjudication_dossiers(_FIXTURE)[0]
    tampered = replace(dossier, oracle_witness=dossier.oracle_witness + " tampered")

    assert tampered.valid
    assert tampered.dossier_id != dossier.dossier_id
    assert tampered.replay_authorized is False
