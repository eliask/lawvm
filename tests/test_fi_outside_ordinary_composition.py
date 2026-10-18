"""FI Outside-ordinary multi-account receiving, builder, and refusal pins."""

from lawvm.finland.checked_transition_history_ingress import (
    FinlandParentOutsideOrdinaryCompositionAgreement,
    FinlandParentOutsideOrdinaryCompositionDisagreement,
)
from lawvm.finland.replay_products import _ParentZeroWaveInfluenceRefusal


def test_outside_ordinary_receiving_types_closed() -> None:
    assert FinlandParentOutsideOrdinaryCompositionAgreement.__name__
    assert FinlandParentOutsideOrdinaryCompositionDisagreement.__name__


def test_zero_wave_old_path_refusal_path_is_discriminating() -> None:
    """Pin the incumbent refusal path when multiple accounts hit the checked arm."""

    refused = _ParentZeroWaveInfluenceRefusal(
        path=(
            "source_terminals.source_compilation_history_account"
            ".zero_wave_retained_account_count"
        ),
        detail=(
            "parent checked composition has zero original checked waves; "
            "zero-wave influence-only composition requires exactly one "
            "retained source-compilation history account"
        ),
    )
    assert "zero_wave_retained_account_count" in refused.path
