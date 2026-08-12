"""FI production-path witness for same-moment source-order precedence."""

from __future__ import annotations

from lawvm.core.ir import (
    IRNode,
    LegalAddress,
    OperationSource,
    ProvisionTimeline,
    ProvisionVersion,
)
from lawvm.core.semantic_types import IRNodeKind
from lawvm.core.timeline import select_active_version_ex


def test_same_moment_source_sequence_selects_latest_version() -> None:
    """A later operation in one source act owns the same-moment slot."""
    address = LegalAddress(path=(("section", "1"),))
    source = OperationSource(statute_id="2099/precedence")
    versions = (
        ProvisionVersion(
            effective="2099-01-01",
            enacted="2098-12-01",
            content=IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="earlier source operation",
            ),
            source=source,
            operation_sequence=1,
        ),
        ProvisionVersion(
            effective="2099-01-01",
            enacted="2098-12-01",
            content=IRNode(
                kind=IRNodeKind.SECTION,
                label="1",
                text="later source operation",
            ),
            source=source,
            operation_sequence=2,
        ),
    )

    result = select_active_version_ex(
        ProvisionTimeline(address=address, versions=versions),
        "2099-06-01",
    )

    assert result.selection_status == "selected"
    assert result.version is versions[1]
    assert result.version.content is not None
    assert result.version.content.text == "later source operation"
