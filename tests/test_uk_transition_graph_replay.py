from __future__ import annotations

from types import SimpleNamespace
import sys
import types
from typing import Any, cast

from lawvm.core.ir import IRNode, IRStatute, LegalAddress, LegalOperation
from lawvm.core.provenance import OperationSource
from lawvm.core.semantic_types import IRNodeKind, StructuralAction
from lawvm.tools.export_transition_graph import ReplayBundle
from lawvm.uk_legislation import transition_graph_replay
from lawvm.uk_legislation.transition_graph_profile import (
    uk_transition_graph_export_profile,
)


_XML_NS = (
    b'<Legislation xmlns:dc="http://purl.org/dc/elements/1.1/" '
    b'xmlns:ukm="http://www.legislation.gov.uk/namespaces/metadata">'
)


def _enacted_xml(*, enactment_date: str | None) -> bytes:
    date_xml = (
        f'<ukm:EnactmentDate Date="{enactment_date}"/>'.encode("ascii")
        if enactment_date is not None
        else b""
    )
    return _XML_NS + b"<Metadata><dc:title>Fixture Act</dc:title>" + date_xml + b"</Metadata></Legislation>"


def _base_ir() -> IRStatute:
    return IRStatute(
        statute_id="ukpga/1900/1",
        title="Fixture Act",
        body=IRNode(kind=IRNodeKind.BODY),
    )


def _op(op_id: str, effective: str = "") -> LegalOperation:
    return LegalOperation(
        op_id=op_id,
        sequence=0,
        action=StructuralAction.REPLACE,
        target=LegalAddress(path=(("section", "1"),)),
        source=OperationSource(
            statute_id="ukpga/1901/2",
            effective=effective,
        ),
    )


def _run_with_fakes(monkeypatch, *, enacted_xml: bytes, ops: list[LegalOperation]) -> ReplayBundle:
    class Archive:
        def __init__(self, _path, **_kwargs) -> None:
            pass

        def __enter__(self) -> "Archive":
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def get(self, _locator: str) -> bytes:
            return enacted_xml

    fake_farchive = types.ModuleType("farchive")
    cast(Any, fake_farchive).Farchive = Archive
    monkeypatch.setitem(sys.modules, "farchive", fake_farchive)

    base = _base_ir()

    def fake_load_enacted_base(*_args: object, **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(base_ir=base)

    monkeypatch.setattr(
        "lawvm.uk_legislation.enacted_base_loader.load_enacted_base",
        fake_load_enacted_base,
    )

    class Pipeline:
        def __init__(self, _repo_root) -> None:
            pass

        def compile_ops_for_statute(self, *_args: object, **_kwargs: object) -> list[LegalOperation]:
            return list(ops)

    monkeypatch.setattr(
        "lawvm.uk_legislation.uk_amendment_replay.UKReplayPipeline",
        Pipeline,
    )
    return transition_graph_replay.run_uk_transition_graph_replay(
        "ukpga/1900/1",
        profile=uk_transition_graph_export_profile(),
    )


def test_enacted_date_requires_one_valid_xml_witness() -> None:
    assert transition_graph_replay._resolve_enacted_date(
        _enacted_xml(enactment_date="1900-01-02")
    ) == "1900-01-02"
    assert transition_graph_replay._resolve_enacted_date(
        _enacted_xml(enactment_date=None)
    ) == ""
    conflicting = _enacted_xml(enactment_date="1900-01-02").replace(
        b"</Metadata>", b'<ukm:EnactmentDate Date="1900-01-03"/></Metadata>'
    )
    assert transition_graph_replay._resolve_enacted_date(conflicting) == ""
    malformed = _enacted_xml(enactment_date="1900-01-02").replace(
        b"</Metadata>", b'<ukm:EnactmentDate Date="not-a-date"/></Metadata>'
    )
    assert transition_graph_replay._resolve_enacted_date(malformed) == ""


def test_transition_graph_records_undated_ops_instead_of_assigning_them(monkeypatch) -> None:
    dated = _op("dated", "1901-02-03")
    undated = _op("undated")
    bundle = _run_with_fakes(
        monkeypatch,
        enacted_xml=_enacted_xml(enactment_date="1900-01-02"),
        ops=[dated, undated],
    )
    assert bundle.change_dates == ["1900-01-02", "1901-02-03"]
    assert [op.op_id for op in bundle.lo_ops] == ["dated", "undated"]
    assert [pathology.code for pathology in bundle.source_pathologies] == [
        transition_graph_replay.UK_TRANSITION_GRAPH_UNDATED_OPERATION_WITHHELD_RULE_ID
    ]
    pathology = bundle.source_pathologies[0]
    assert pathology.detail["undated_op_ids"] == ("undated",)


def test_transition_graph_does_not_guess_enacted_date_from_statute_id(monkeypatch) -> None:
    bundle = _run_with_fakes(
        monkeypatch,
        enacted_xml=_enacted_xml(enactment_date=None),
        ops=[_op("dated", "1901-02-03")],
    )
    assert bundle.change_dates == ["1901-02-03"]
    assert [pathology.code for pathology in bundle.source_pathologies] == [
        transition_graph_replay.UK_TRANSITION_GRAPH_ENACTMENT_DATE_UNAVAILABLE_RULE_ID
    ]
    assert "1900-01-01" not in bundle.change_dates
