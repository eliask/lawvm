"""Rank-23 conservation: a missing amendment source surfaces a residual.

``_read_amendment_candidates`` must not silently shorten the replay plan when
``corpus.read_source`` returns no bytes for a child amendment. The drop is
recorded as a typed ``AmendmentSourcePathology`` (mirroring amendment_index's
``fi_amendment_index_source_vts_artifact_missing`` for the identical condition),
and the SELECTED candidate set is unchanged for the candidates that DO have a
source.
"""
from __future__ import annotations

import datetime as dt
from typing import cast

import lxml.etree as etree
import pytest

import lawvm.finland.amendment_selection as sel
from lawvm.corpus_store import CorpusStore
from lawvm.finland.corpus import get_corpus_store
from lawvm.finland.source_model import AmendmentSourceModel, SourceMetadataSeed


_PRESENT_XML = (
    b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
    b"<act><preface><docTitle>Laki esimerkista</docTitle></preface>"
    b"<body><section><num>1 \xc2\xa7</num></section></body></act>"
    b"</akomaNtoso>"
)
_BASE_2000_3_XML = _PRESENT_XML.replace(
    b"<preface>",
    b"<preface><docNumber>3/2000</docNumber>",
)


class _PartialCorpus:
    """Returns source bytes for one child amendment, None for the other."""

    def __init__(self, missing_id: str) -> None:
        self._missing_id = missing_id

    def read_source(self, amendment_id: str) -> bytes | None:
        if amendment_id == self._missing_id:
            return None
        return _PRESENT_XML


def test_missing_source_surfaces_residual_selected_set_unchanged(monkeypatch) -> None:
    parent_id = "2000/1"
    present_id = "2001/10"
    missing_id = "2002/20"

    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [present_id, missing_id]},
    )

    corpus = cast(CorpusStore, _PartialCorpus(missing_id=missing_id))
    candidates, residuals = sel._read_amendment_candidates(parent_id, corpus)

    # The present-source candidate is read normally; the missing one is NOT in
    # the candidate (selected) set...
    assert [c.amendment_id for c in candidates] == [present_id]

    # ...but it is conserved as a typed source-pathology residual rather than a
    # silent ``continue``.
    assert len(residuals) == 1
    residual = residuals[0]
    assert residual.amendment_id == missing_id
    assert residual.family == "source_pathology"
    assert residual.phase == "acquisition"
    assert residual.rule_id == "fi_amendment_selection_source_artifact_missing"


def test_all_sources_present_yields_no_residual(monkeypatch) -> None:
    parent_id = "2000/2"
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: ["2001/11"]},
    )

    class _FullCorpus:
        def read_source(self, amendment_id: str) -> bytes | None:
            return _PRESENT_XML

    candidates, residuals = sel._read_amendment_candidates(
        parent_id, cast(CorpusStore, _FullCorpus())
    )

    assert [c.amendment_id for c in candidates] == ["2001/11"]
    assert residuals == ()


def test_real_selection_title_seed_rebinds_to_same_xml_fact(monkeypatch) -> None:
    amendment_id = "2026/234"
    parent_id = "2014/1444"
    corpus = get_corpus_store()
    source_bytes = corpus.read_source(amendment_id)
    assert source_bytes is not None
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )

    candidates, _residuals = sel._read_amendment_candidates(parent_id, corpus)
    assert len(candidates) == 1
    candidate = candidates[0]
    model = AmendmentSourceModel.from_tree(
        etree.fromstring(source_bytes),
        source_ref=amendment_id,
        source_bytes=source_bytes,
        metadata_seed=SourceMetadataSeed(
            source_issue_date=candidate.issue_date,
            source_title=candidate.title,
            effective_date=candidate.effective_date,
            effective_date_step=candidate.effective_date_step,
            effective_date_qualification=candidate.effective_date_qualification,
        ),
    )

    assert model.metadata_surface().source_title == candidate.title


@pytest.mark.parametrize(
    ("parent_id", "amendment_id", "expected_date"),
    (
        ("2008/400", "2011/574", dt.date(2011, 6, 1)),
        ("2021/153", "2022/509", dt.date(2022, 8, 1)),
    ),
)
def test_closed_cross_act_opening_variant_is_selected_with_residual(
    monkeypatch,
    parent_id: str,
    amendment_id: str,
    expected_date: dt.date,
) -> None:
    corpus = get_corpus_store()
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )
    monkeypatch.setattr(sel, "amendment_child_edges_by_parent", lambda: {})

    candidates, residuals = sel._read_amendment_candidates(parent_id, corpus)

    assert residuals == ()
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.amendment_id == amendment_id
    assert candidate.effective_date == expected_date
    qualification = candidate.effective_date_qualification
    assert qualification is not None
    assert qualification.cross_act_commencement_change is None
    assert qualification.cross_act_commencement_residual is not None


def test_selection_qualifies_corrected_source_before_ordering(monkeypatch) -> None:
    amendment_id = "2021/1331"
    parent_id = "test/correction-aware-selection"
    corpus = get_corpus_store()
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )

    corrected, corrected_residuals = sel._read_amendment_candidates(
        parent_id,
        corpus,
        apply_source_corrections=True,
    )
    raw, raw_residuals = sel._read_amendment_candidates(
        parent_id,
        corpus,
        apply_source_corrections=False,
    )

    assert corrected_residuals == ()
    assert raw_residuals == ()
    assert corrected[0].effective_date == dt.date(2022, 1, 1)
    assert raw[0].effective_date == dt.date(2021, 1, 1)
    assert corrected[0].effective_date_qualification is not None
    authority = corrected[0].effective_date_qualification.authority
    assert authority is not None
    assert authority.effective_date == corrected[0].effective_date


def test_real_corrected_source_residual_retains_correction_evidence(monkeypatch) -> None:
    amendment_id = "2009/132"
    parent_id = "test/corrected-compatibility-residual"
    corpus = get_corpus_store()
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )

    candidates, residuals = sel._read_amendment_candidates(parent_id, corpus)

    assert [candidate.amendment_id for candidate in candidates] == [amendment_id]
    compatibility = next(
        residual
        for residual in residuals
        if residual.strict_disposition == "block"
    )
    assert compatibility.source_correction_evidence is not None
    assert compatibility.source_correction_evidence.correction_op_ids


def test_replay_plan_cutoff_uses_corrected_date_and_conserves_strict_rejection(
    monkeypatch,
) -> None:
    """The real plan seam orders the selected source lane, not raw metadata."""
    from types import SimpleNamespace

    from lawvm.finland.replay_pipeline import prepare_replay_plan

    corrected_id = "2021/1331"
    neighbor_id = "2021/9000"
    parent_id = "2000/2"
    real_corpus = get_corpus_store()
    parent_xml = _PRESENT_XML.replace(
        b"<preface>",
        b"<preface><docNumber>2/2000</docNumber>",
    )
    neighbor_xml = (
        b"<akomaNtoso><act><preface><docTitle>Neighbor</docTitle></preface><body>"
        b'<hcontainer name="entryIntoForce"><content>'
        b"<p>T\xc3\xa4m\xc3\xa4 laki tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 helmikuuta 2021.</p>"
        b"</content></hcontainer></body></act></akomaNtoso>"
    )

    class _PlanCorpus:
        def read_source(self, statute_id: str) -> bytes | None:
            if statute_id == parent_id:
                return parent_xml
            if statute_id == neighbor_id:
                return neighbor_xml
            return real_corpus.read_source(statute_id)

        def load_spine_base_ir(
            self,
            sid: str,
            base_ir: object,
            base_xml_bytes: bytes,
        ) -> None:
            return None

    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [corrected_id, neighbor_id]},
    )
    monkeypatch.setattr(sel, "amendment_child_edges_by_parent", lambda: {})
    monkeypatch.setattr(
        sel,
        "get_consolidated_meta",
        lambda *_args, **_kwargs: (dt.date(2021, 6, 1), None),
    )
    monkeypatch.setattr(
        sel,
        "get_consolidated_oracle_reflected_source_vts_children",
        lambda *_args, **_kwargs: (),
    )

    def build_plan(strict_profile):
        return prepare_replay_plan(
            parent_id,
            mode="legal_pit",
            strict_profile=strict_profile,
            corpus=cast(CorpusStore, _PlanCorpus()),
            stop_before="",
            label_postprocessor=lambda _sid, label: label,
            get_replay_profile=lambda _mode: SimpleNamespace(
                normalize_replay_text=False
            ),
            resolve_applicable_amendment_records=(
                sel.resolve_applicable_amendment_records
            ),
            get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
            extract_inline_corrections=lambda xml_bytes, _sid: ([], xml_bytes),
        )

    corrected_plan = build_plan(None)
    assert corrected_plan.amendment_ids == [neighbor_id]
    excluded = next(
        residual
        for residual in corrected_plan.amendment_selection_residuals
        if residual.amendment_id == corrected_id
    )
    assert excluded.rule_id == sel.AMENDMENT_OUT_OF_SCOPE_REASON_CODE
    assert excluded.source_correction_evidence is not None
    assert excluded.source_correction_evidence.correction_op_ids == (
        "body_patch/2021/1331/0",
    )

    strict_plan = build_plan(
        SimpleNamespace(allows_source_correction_rules=False)
    )
    assert strict_plan.amendment_ids == [corrected_id, neighbor_id]
    corrected_record = next(
        record
        for record in strict_plan.amendment_records
        if record["statute_id"] == corrected_id
    )
    assert corrected_record["effective_date"] == "2021-01-01"
    rejected = corrected_record["rejected_source_correction_evidence"]
    assert isinstance(rejected, dict)
    assert rejected["correction_op_ids"] == ("body_patch/2021/1331/0",)


def test_legacy_compatibility_handoff_is_visible_and_strict_blocking(monkeypatch) -> None:
    parent_id = "2000/2"
    amendment_id = "2001/11"
    source_bytes = (
        b"<akomaNtoso><act><body>"
        b'<hcontainer name="entryIntoForce"><content>'
        b"<p>T\xc3\xa4m\xc3\xa4 laki tulee voimaan 1 p\xc3\xa4iv\xc3\xa4n\xc3\xa4 tammikuuta 2002.</p>"
        b"<p>Siirtym\xc3\xa4s\xc3\xa4\xc3\xa4nn\xc3\xb6s.</p>"
        b"</content></hcontainer></body></act></akomaNtoso>"
    )
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )

    class _CompatibilityCorpus:
        def read_source(self, sid: str) -> bytes | None:
            return source_bytes if sid == amendment_id else None

    candidates, residuals = sel._read_amendment_candidates(
        parent_id,
        cast(CorpusStore, _CompatibilityCorpus()),
    )

    assert [candidate.amendment_id for candidate in candidates] == [amendment_id]
    assert len(residuals) == 1
    residual = residuals[0]
    assert not residual.blocking
    assert residual.strict_disposition == "block"
    assert residual.source_snippet.startswith("Tämä laki tulee voimaan")
    assert residual.rule_id == "fi_entry_into_force_multi_paragraph_legacy_family_deferred"


def test_real_fixed_application_selects_exact_own_date_and_keeps_residual(
    monkeypatch,
) -> None:
    parent_id = "1992/1164"
    amendment_ids = ("2011/224", "2011/225")
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: list(amendment_ids)},
    )
    monkeypatch.setattr(
        sel,
        "amendment_child_edges_by_parent",
        lambda: {
            parent_id: [
                (amendment_id, "oracle_amendedBy")
                for amendment_id in amendment_ids
            ]
        },
    )

    candidates, residuals = sel._read_amendment_candidates(
        parent_id,
        get_corpus_store(),
    )

    assert residuals == ()
    assert tuple(
        candidate.amendment_id for candidate in candidates
    ) == amendment_ids
    assert all(
        candidate.effective_date == dt.date(2011, 3, 31)
        for candidate in candidates
    )
    for candidate in candidates:
        qualification = candidate.effective_date_qualification
        assert qualification is not None
        assert qualification.authority is not None
        assert qualification.authority.effective_date == dt.date(2011, 3, 31)
        residual = qualification.cross_act_commencement_residual
        assert residual is not None
        assert residual.reason_code == (
            "fi_cross_act_commencement_provision_"
            "fixed_application_unrepresented"
        )
        assert residual.clause_snippet == (
            "Voimaantulosäännöksen 3\u2009momenttia sovelletaan kuitenkin "
            "1\u2009päivästä tammikuuta 2011."
        )
        assert residual.replay_authorized is False


def test_real_cross_act_temporal_trigger_is_selected_with_preserved_residual(
    monkeypatch,
) -> None:
    parent_id = "1996/931"
    amendment_id = "2000/1184"
    expected_clause = (
        "Tämä laki tulee voimaan asetuksella säädettävänä ajankohtana."
    )
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )
    monkeypatch.setattr(
        sel,
        "amendment_child_edges_by_parent",
        lambda: {parent_id: [(amendment_id, "oracle_amendedBy")]},
    )
    original_witness_lookup = sel.separate_commencement_law_witnesses_for_targets
    routed_target_sets: list[tuple[tuple[str, ...], tuple[str, ...]]] = []

    def observed_witness_lookup(
        target_statute_ids,
        *,
        list_only_target_statute_ids=(),
    ):
        targets = tuple(target_statute_ids)
        list_only = tuple(list_only_target_statute_ids)
        routed_target_sets.append((targets, list_only))
        return original_witness_lookup(
            targets,
            list_only_target_statute_ids=list_only,
        )

    monkeypatch.setattr(
        sel,
        "separate_commencement_law_witnesses_for_targets",
        observed_witness_lookup,
    )

    candidates, residuals = sel._read_amendment_candidates(
        parent_id,
        get_corpus_store(),
    )

    assert routed_target_sets == [((amendment_id,), ())]
    assert residuals == ()
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.amendment_id == amendment_id
    assert candidate.effective_date == dt.date(2002, 1, 17)
    assert candidate.effective_date_step == (
        "typed_cross_source_commencement_trigger"
    )
    qualification = candidate.effective_date_qualification
    assert qualification is not None
    trigger = qualification.cross_source_commencement_trigger
    assert trigger is not None
    assert trigger.target_statute_id == amendment_id
    assert trigger.target_instrument_id == "2000/52"
    assert trigger.trigger_source_ref == "2002/11"
    assert trigger.trigger_source_provision_ref == "2002/11/1"
    assert trigger.source_anchor.source_artifact_id == "2002/11"
    residual = qualification.cross_act_commencement_residual
    assert residual is not None
    assert residual.reason_code == (
        "fi_cross_act_commencement_pending_decree_unresolved"
    )
    assert residual.clause_snippet == expected_clause
    assert residual.replay_authorized is False


def test_real_attachment_commencement_target_stays_localized_at_selection(
    monkeypatch,
) -> None:
    parent_id = "1998/238"
    amendment_id = "2000/588"
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )
    monkeypatch.setattr(
        sel,
        "amendment_child_edges_by_parent",
        lambda: {parent_id: [(amendment_id, "oracle_amendedBy")]},
    )

    candidates, residuals = sel._read_amendment_candidates(
        parent_id,
        get_corpus_store(),
    )

    assert candidates == ()
    assert len(residuals) == 1
    residual = residuals[0]
    assert residual.amendment_id == amendment_id
    assert residual.rule_id == "fi_cross_act_commencement_target_unqualified"
    assert "liitteen 3 kohdan 1 voimaantulosäännöksen" in (
        residual.source_snippet
    )
    assert residual.blocking is True
    assert residual.strict_disposition == "block"


@pytest.mark.parametrize(
    ("source_bytes", "expected_rule_id"),
    (
        (
            b"<akomaNtoso><act><body/><body/></act></akomaNtoso>",
            "fi_entry_into_force_body_ambiguous",
        ),
        (
            b"<akomaNtoso><act><body/></act><act><body/></act></akomaNtoso>",
            "fi_entry_into_force_act_ambiguous",
        ),
    ),
)
def test_selection_blocks_ambiguous_direct_act_or_body_population(
    monkeypatch,
    source_bytes: bytes,
    expected_rule_id: str,
) -> None:
    parent_id = "2000/2"
    amendment_id = "2001/11"
    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )

    class _AmbiguousPopulationCorpus:
        def read_source(self, sid: str) -> bytes | None:
            return source_bytes if sid == amendment_id else None

    candidates, residuals = sel._read_amendment_candidates(
        parent_id,
        cast(CorpusStore, _AmbiguousPopulationCorpus()),
    )

    assert candidates == ()
    assert len(residuals) == 1
    assert residuals[0].amendment_id == amendment_id
    assert residuals[0].blocking
    assert residuals[0].strict_disposition == "block"
    assert residuals[0].rule_id == expected_rule_id


def test_tuple_adapter_carries_residuals_through_residuals_out(monkeypatch) -> None:
    """The live replay path uses the backward tuple adapter; it must NOT drop the
    selection residuals. With a ``residuals_out`` sink supplied (as the replay
    pipeline does) a missing amendment source surfaces THROUGH the adapter while
    the selected record set is unchanged."""
    parent_id = "2000/3"
    present_id = "2001/12"
    missing_id = "2002/22"

    monkeypatch.setattr(
        sel,
        "amendment_children_by_parent",
        lambda: {parent_id: [present_id, missing_id]},
    )
    # Pin the oracle context so selection is corpus-source driven only.
    monkeypatch.setattr(sel, "get_consolidated_meta", lambda *_a, **_k: (None, None))
    monkeypatch.setattr(
        sel,
        "get_consolidated_oracle_reflected_source_vts_children",
        lambda *_a, **_k: (),
    )

    corpus = cast(CorpusStore, _PartialCorpus(missing_id=missing_id))
    residuals_out: list[sel.AmendmentSourcePathology] = []
    records, _cutoff, _oracle_version = sel.resolve_applicable_amendment_records(
        parent_id,
        "legal_pit",
        corpus=corpus,
        residuals_out=residuals_out,
    )

    # Selected set: only the candidate with a present source.
    assert [str(rec["statute_id"]) for rec in records] == [present_id]
    # Residual reaches the caller THROUGH the adapter (not dropped).
    assert [r.amendment_id for r in residuals_out] == [missing_id]
    assert residuals_out[0].rule_id == "fi_amendment_selection_source_artifact_missing"

    # And without a sink the tuple shape/selected set are exactly as before.
    records_no_sink, _c2, _o2 = sel.resolve_applicable_amendment_records(
        parent_id,
        "legal_pit",
        corpus=corpus,
    )
    assert [str(rec["statute_id"]) for rec in records_no_sink] == [present_id]


def test_build_amendment_selection_source_pathologies_projects_to_sink() -> None:
    """The residuals are convertible to the SourcePathology carrier the replay
    pipeline already surfaces (warnings/meta/strict findings)."""
    from lawvm.core.compile_result import SourcePathology
    from lawvm.finland.replay_pipeline import (
        build_amendment_selection_source_pathologies,
    )

    residual = sel.AmendmentSourcePathology(
        rule_id="fi_amendment_selection_source_artifact_missing",
        family="source_pathology",
        phase="acquisition",
        reason="missing source bytes",
        amendment_id="2002/22",
    )
    pathologies = build_amendment_selection_source_pathologies(
        (residual,), parent_id="2000/3"
    )
    assert len(pathologies) == 1
    pathology = pathologies[0]
    assert isinstance(pathology, SourcePathology)
    assert pathology.code == "fi_amendment_selection_source_artifact_missing"
    assert pathology.source_statute == "2002/22"
    assert pathology.detail["amendment_id"] == "2002/22"
    assert pathology.detail["parent_statute"] == "2000/3"
    assert pathology.detail["family"] == "source_pathology"


def test_prepare_replay_plan_carries_amendment_selection_residuals() -> None:
    """End-to-end through the replay pipeline boundary: a resolver that reports a
    missing-source residual via ``residuals_out`` lands it on the ReplayPlan, so
    the entrypoint can project it onto the production source-pathology ledger.
    The selected amendment records are unchanged."""
    from types import SimpleNamespace

    from lawvm.finland.replay_pipeline import prepare_replay_plan

    base_xml = _BASE_2000_3_XML

    class _BaseCorpus:
        def read_source(self, statute_id: str) -> bytes | None:
            return base_xml

        def load_spine_base_ir(self, sid: str, base_ir: object, base_xml_bytes: bytes) -> None:
            return None

    residual = sel.AmendmentSourcePathology(
        rule_id="fi_amendment_selection_source_artifact_missing",
        family="source_pathology",
        phase="acquisition",
        reason="missing source bytes",
        amendment_id="2002/22",
    )

    def resolver(
        _sid,
        _mode,
        corpus=None,
        residuals_out=None,
        apply_source_corrections=True,
    ):
        if residuals_out is not None:
            residuals_out.append(residual)
        return ([{"sequence": 1, "statute_id": "2001/12", "included": True}], None, "")

    plan = prepare_replay_plan(
        "2000/3",
        mode="legal_pit",
        strict_profile=None,
        corpus=cast(CorpusStore, _BaseCorpus()),
        stop_before="",
        label_postprocessor=lambda _sid, label: label,
        get_replay_profile=lambda _mode: SimpleNamespace(normalize_replay_text=False),
        resolve_applicable_amendment_records=resolver,
        get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
        extract_inline_corrections=lambda xml_bytes, _sid: ([], xml_bytes),
    )

    # Residual reached the plan (the production-visible carrier the entrypoint
    # projects into signals.source_pathologies).
    assert [r.amendment_id for r in plan.amendment_selection_residuals] == ["2002/22"]
    # Selected records unchanged.
    assert [str(rec["statute_id"]) for rec in plan.amendment_records] == ["2001/12"]


def test_prepare_replay_plan_blocks_unresolved_ordering_authority() -> None:
    """A blocking selection residual stops before any partial replay plan exists."""
    from types import SimpleNamespace

    from lawvm.finland.replay_pipeline import (
        BlockingAmendmentSelectionResiduals,
        prepare_replay_plan,
    )

    class _BaseCorpus:
        def read_source(self, statute_id: str) -> bytes | None:
            return _BASE_2000_3_XML

        def load_spine_base_ir(
            self,
            sid: str,
            base_ir: object,
            base_xml_bytes: bytes,
        ) -> None:
            return None

    residual = sel.AmendmentSourcePathology(
        rule_id="fi_entry_into_force_meta_clause_unresolved",
        family="temporal_recovery",
        phase="acquisition",
        reason="typed commencement qualification unresolved",
        amendment_id="2000/1021",
        blocking=True,
        strict_disposition="block",
        source_snippet="Tämä laki tulee voimaan eri ajankohtina.",
    )

    def resolver(
        _sid,
        _mode,
        corpus=None,
        residuals_out=None,
        apply_source_corrections=True,
    ):
        if residuals_out is not None:
            residuals_out.append(residual)
        return ([{"sequence": 1, "statute_id": "2001/12", "included": True}], None, "")

    with pytest.raises(BlockingAmendmentSelectionResiduals) as exc_info:
        prepare_replay_plan(
            "2000/3",
            mode="legal_pit",
            strict_profile=None,
            corpus=cast(CorpusStore, _BaseCorpus()),
            stop_before="",
            label_postprocessor=lambda _sid, label: label,
            get_replay_profile=lambda _mode: SimpleNamespace(
                normalize_replay_text=False
            ),
            resolve_applicable_amendment_records=resolver,
            get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
            extract_inline_corrections=lambda xml_bytes, _sid: ([], xml_bytes),
        )
    assert exc_info.value.residuals == (residual,)
