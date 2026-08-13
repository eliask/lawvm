from __future__ import annotations

from typing import Any, cast

import pytest

from lawvm.core.invariant_surface_matrix import (
    FI_REPLAY_FOLD_SURFACE,
    REPLAY_PROFILE_META_SHAPE_RULE_ID,
    record_replay_profile,
)


def test_record_replay_profile_rejects_unowned_metadata_shape() -> None:
    with pytest.raises(TypeError, match=REPLAY_PROFILE_META_SHAPE_RULE_ID):
        record_replay_profile(
            cast(Any, {"replay_invariant_profiles": object()}),
            FI_REPLAY_FOLD_SURFACE,
        )
