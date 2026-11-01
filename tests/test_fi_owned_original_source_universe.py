"""The pinned 2023/127 universe is not a source for another parent."""

from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    owned_original_source_universe,
)
from lawvm.finland.original_enactment_source_completeness.pins import (
    ORIGINAL_ENACTMENT_WORK_ID,
)
from lawvm.finland.original_enactment_source_completeness.universe import (
    OriginalEnactmentUniverse,
)


def test_primary_universe_is_only_for_its_work() -> None:
    primary = owned_original_source_universe(ORIGINAL_ENACTMENT_WORK_ID)
    assert type(primary) is OriginalEnactmentUniverse
    assert owned_original_source_universe("1996/1200") is None
    assert owned_original_source_universe("2026/87") is None
