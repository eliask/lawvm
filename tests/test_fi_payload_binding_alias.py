"""Regression witnesses for FI target/SV payload-coordinate aliases."""


from farchive import Farchive
from lxml import etree
import pytest

from lawvm.corpus_store import resolve_farchive_path
from lawvm.core.expression_account import LanguageTag
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.finland.expression_lane import FinlandExpressionLane
from lawvm.finland.payload_realization_binding import (
    PayloadRealizationBindingStatus,
    PayloadRealizationRelation,
)
from lawvm.finland.source_model import AmendmentSourceModel
from lawvm.finland.transparent_store import TransparentCorpusStore

def _model(*, sv_formula: str, sv_chapter: str = "4") -> AmendmentSourceModel:
    fi = """
    <akomaNtoso><act><preamble><formula>
      <p>muutetaan 3 luvun 16 § näin kuuluvaksi:</p>
    </formula></preamble><body>
      <chapter><num>3 luku</num><section><num>16 §</num>
        <content><p>finsk target</p></content>
      </section></chapter>
    </body></act></akomaNtoso>
    """.encode()
    sv = f"""
    <akomaNtoso><act><preamble><formula name="enactingClause"><p>
      {sv_formula}
    </p></formula></preamble><body>
      <chapter><num>{sv_chapter} kap.</num><section><num>16 §</num>
        <content><p>svensk target</p></content>
      </section></chapter>
    </body></act></akomaNtoso>
    """.encode()
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    return AmendmentSourceModel.from_tree(
        etree.fromstring(fi),
        source_ref="2099/16",
        source_bytes=fi,
        payload_tree=lane.normalized_payload_tree(sv),
        payload_source_bytes=sv,
        payload_language=LanguageTag(value="sv"),
    )


def test_unscoped_sv_reference_selects_one_payload_unit_for_fi_scoped_target() -> None:
    model = _model(sv_formula="ändras 16 § som följer:")

    binding = model.payload_realization_binding("section", "16", target_chapter="3")
    payload = model.lookup_payload_ir("section", "16", target_chapter="3")

    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert binding.relation is PayloadRealizationRelation.SOURCE_ADDRESS_ALIAS
    assert str(binding.legal_target) == "chapter:3/section:16"
    assert str(binding.payload_source_address) == "section:16"
    assert binding.payload_source_unit_id == "section:4/16"
    assert payload.lookup_status == "unique"
    assert payload.payload_ir is not None
    assert "svensk target" in irnode_to_text(payload.payload_ir)


def test_explicit_conflicting_sv_scope_is_not_an_alias() -> None:
    model = _model(sv_formula="ändras 4 kap. 16 § som följer:")

    binding = model.payload_realization_binding("section", "16", target_chapter="3")

    assert binding.binding_status is PayloadRealizationBindingStatus.CONTRADICTION
    assert binding.relation is PayloadRealizationRelation.AMBIGUOUS
    assert "conflicts with the FI target" in binding.blocking_residual
    assert binding.replay_authorized is False


def test_payload_johtolause_is_extracted_once_per_source_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Binding/evidence probes share one mutation-safe payload scan."""

    from lawvm.finland import metadata

    model = _model(sv_formula="ändras 16 § som följer:")
    original = metadata.get_johtolause_from_tree
    calls = 0

    def counted(tree: etree._Element) -> str:
        nonlocal calls
        calls += 1
        return original(tree)

    monkeypatch.setattr(metadata, "get_johtolause_from_tree", counted)

    references = model.payload_language_scoped_references()
    binding = model.payload_realization_binding(
        "section", "16", target_chapter="3"
    )

    assert references == ()
    assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
    assert calls == 1


def test_operation_section_lookup_reuses_one_structural_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeated row-alias probes do not rescan the operation XML root."""

    model = _model(sv_formula="ändras 16 § som följer:")
    original = AmendmentSourceModel._source_scope_for_element
    calls = 0

    def counted(cls: type[AmendmentSourceModel], element: etree._Element) -> tuple[
        str | None, str | None
    ]:
        nonlocal calls
        calls += 1
        return original(element)

    monkeypatch.setattr(
        AmendmentSourceModel,
        "_source_scope_for_element",
        classmethod(counted),
    )

    first = model._unique_source_section_element(
        "16", target_chapter="3", target_part=None
    )
    second = model._unique_source_section_element(
        "16", target_chapter="3", target_part=None
    )

    assert first is not None
    assert first is second
    assert calls == 1


def test_real_1995_1171_uses_sv_chapter_four_for_fi_chapter_three_section() -> None:
    archive_path = resolve_farchive_path("finlex.farchive")[0]
    if not archive_path.exists():
        pytest.skip("the local Finlex archive is not present")

    store = TransparentCorpusStore(Farchive(str(archive_path), readonly=True), cache_only=True)
    lane = FinlandExpressionLane.fi_johtolause_sv_body()
    try:
        fi = store.read_source_expression(lane.expression_ref("1995/1171", lane.operation_language))
        sv = store.read_source_expression(lane.expression_ref("1995/1171", lane.payload_language))
        if fi is None or sv is None:
            pytest.skip("the local archive lacks the FI/SV 1995/1171 pair")
        model = AmendmentSourceModel.from_tree(
            etree.fromstring(fi),
            source_ref="1995/1171",
            source_bytes=fi,
            payload_tree=lane.normalized_payload_tree(sv),
            payload_source_bytes=sv,
            payload_language=LanguageTag(value="sv"),
        )

        binding = model.payload_realization_binding("section", "16", target_chapter="3")
        payload = model.lookup_payload_ir("section", "16", target_chapter="3")

        assert binding.binding_status is PayloadRealizationBindingStatus.PROVED
        assert binding.relation is PayloadRealizationRelation.SOURCE_ADDRESS_ALIAS
        assert str(binding.legal_target) == "chapter:3/section:16"
        assert str(binding.payload_source_address) == "section:16"
        assert binding.payload_source_unit_id == "section:4/16"
        assert payload.lookup_status == "unique"
        assert payload.payload_ir is not None
        assert "Besiktningar" in irnode_to_text(payload.payload_ir)

        # The canonical FI compiler places the later range leaves under its
        # Finnish operation-body chapter 4 even though the raw ClauseAST keeps
        # the opening ``3 luvun`` range scope.  The paired SV body mirrors that
        # source scope, so binding at the corrected FI target must be proved by
        # the shared operation-body witness rather than by a live-text guess.
        corrected = model.payload_realization_binding(
            "section", "16", target_chapter="4"
        )
        assert corrected.binding_status is PayloadRealizationBindingStatus.PROVED
        assert corrected.relation is PayloadRealizationRelation.IDENTICAL_ADDRESS
        assert corrected.payload_source_unit_id == "section:4/16"
        assert "fi_operation_body_target_scope_reconciled" in corrected.proof_refs
    finally:
        store.close()
