from __future__ import annotations

import hashlib

import pytest

from lawvm.us_federal.release_points import (
    IncorporationAccount,
    PublicLawRef,
    ReleasePointBaseRoleViolation,
    ReleasePointCoordinate,
    ReleasePointRole,
    ReleasePointSourceUnavailable,
    StraddleStatus,
    coordinate_from_archive,
    parse_release_point_label,
    reject_oracle_as_replay_base,
    resolve_straddle,
)
from lawvm.us_federal.sources import UscUslmReleaseIdentity


class _Archive:
    def __init__(self, values: dict[str, bytes]) -> None:
        self.values = values

    def get(self, locator: str) -> bytes | None:
        return self.values.get(locator)

    def locators(self, pattern: str = "%") -> list[str]:
        del pattern
        return sorted(self.values)


def _identity() -> UscUslmReleaseIdentity:
    return UscUslmReleaseIdentity(release_point="119-68", title=10)


def _coordinate(
    *,
    label: str,
    role: ReleasePointRole,
    incorporated: tuple[PublicLawRef, ...],
    excluded: tuple[PublicLawRef, ...] = (),
    title: str = "10",
) -> ReleasePointCoordinate:
    digest = "sha256:" + hashlib.sha256(label.encode()).hexdigest()
    return ReleasePointCoordinate(
        release_label=label,
        title_code=title,
        source_locator=f"us://usc-uslm/{label}/title{title}.xml",
        digest=digest,
        role=role,
        incorporation=IncorporationAccount(incorporated=incorporated, excluded=excluded),
    )


def test_release_point_label_preserves_explicit_exclusions() -> None:
    parsed = parse_release_point_label("119-68not60,61")
    assert parsed.release_point == "119-68"
    assert parsed.excluded_numbers == (60, 61)
    assert [law.label for law in parsed.excluded] == ["119-60", "119-61"]


def test_incorporation_account_rejects_overlap() -> None:
    law = PublicLawRef(119, 60)
    with pytest.raises(ValueError, match="us_release_point_exclusion_account"):
        IncorporationAccount(incorporated=(law,), excluded=(law,))


def test_exact_straddle_requires_one_base_and_after_includes_required_laws() -> None:
    law = PublicLawRef(113, 100)
    base = _coordinate(label="113-99", role=ReleasePointRole.BASE, incorporated=())
    after = _coordinate(label="113-100", role=ReleasePointRole.ORACLE, incorporated=(law,))
    result = resolve_straddle((base,), after, required_laws=(law,))
    assert result.status is StraddleStatus.EXACT
    assert result.comparable
    assert result.base == base


def test_straddle_preserves_ambiguous_missing_and_incommensurate_outcomes() -> None:
    law = PublicLawRef(113, 100)
    after = _coordinate(label="113-100", role=ReleasePointRole.ORACLE, incorporated=(law,))
    base_a = _coordinate(label="113-98", role=ReleasePointRole.BASE, incorporated=())
    base_b = _coordinate(label="113-99", role=ReleasePointRole.BASE, incorporated=())
    assert resolve_straddle((base_a, base_b), after, required_laws=(law,)).status is StraddleStatus.AMBIGUOUS
    assert resolve_straddle((), after, required_laws=(law,)).status is StraddleStatus.MISSING

    wrong_after = _coordinate(label="113-100", role=ReleasePointRole.BASE, incorporated=(law,))
    assert resolve_straddle((base_a,), wrong_after, required_laws=(law,)).status is StraddleStatus.INCOMMENSURATE


def test_oracle_coordinate_cannot_be_replay_base() -> None:
    coordinate = _coordinate(label="113-100", role=ReleasePointRole.ORACLE, incorporated=())
    with pytest.raises(ReleasePointBaseRoleViolation):
        reject_oracle_as_replay_base(coordinate)


def test_coordinate_from_archive_uses_exact_bytes_and_named_missing_locator() -> None:
    identity = _identity()
    content = b"<usc/>"
    archive = _Archive({identity.locator: content})
    coordinate = coordinate_from_archive(
        archive,
        identity,
        role=ReleasePointRole.ORACLE,
        incorporation=IncorporationAccount(),
    )
    assert coordinate.digest == "sha256:" + hashlib.sha256(content).hexdigest()
    assert coordinate.source_locator == identity.locator

    with pytest.raises(ReleasePointSourceUnavailable, match=identity.locator):
        coordinate_from_archive(
            _Archive({}),
            identity,
            role=ReleasePointRole.ORACLE,
            incorporation=IncorporationAccount(),
        )
