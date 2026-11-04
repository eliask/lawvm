"""Rank-23 conservation: a missing amendment source surfaces a residual.

``_read_amendment_candidates`` must not silently shorten the replay plan when
``corpus.read_source`` returns no bytes for a child amendment. The drop is
recorded as a typed ``AmendmentSourcePathology`` (mirroring amendment_index's
``fi_amendment_index_source_vts_artifact_missing`` for the identical condition),
and the SELECTED candidate set is unchanged for the candidates that DO have a
source.
"""
import datetime as dt
from dataclasses import replace
import hashlib
from collections import Counter
from typing import cast

import lxml.etree as etree
import pytest

import lawvm.finland.amendment_index as amendment_index
import lawvm.finland.amendment_selection as sel
from lawvm.corpus_store import CorpusStore
from lawvm.finland.consolidated_artifacts import ConsolidatedArtifactSelector
from lawvm.finland.corpus import (
    get_consolidated_oracle_context,
    get_consolidated_oracle_suspect,
    get_corpus_store,
)
from lawvm.finland.source_model import AmendmentSourceModel, SourceMetadataSeed
from tests.pinned_manifestation_archive import PinnedManifestationArchive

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

    from lawvm.finland.ops import get_replay_profile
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
            get_replay_profile=get_replay_profile,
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
    from lawvm.finland.ops import get_replay_profile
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
        get_replay_profile=get_replay_profile,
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
    from lawvm.finland.ops import get_replay_profile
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
            get_replay_profile=get_replay_profile,
            resolve_applicable_amendment_records=resolver,
            get_consolidated_oracle_suspect=lambda _sid, corpus=None: None,
            extract_inline_corrections=lambda xml_bytes, _sid: ([], xml_bytes),
        )
    assert exc_info.value.residuals == (residual,)


@pytest.mark.parametrize(
    (
        "parent_id",
        "version_tag",
        "expected_amendment_id",
        "expected_cutoff",
        "expected_effective",
        "expected_oracle_digest",
    ),
    (
        (
            "2023/127",
            "20260087",
            "2026/87",
            dt.date(2026, 1, 22),
            dt.date(2026, 1, 26),
            "268edbf09e4588742d76ce742f164cf8ff92b5a36e34e2a218083268b639ad10",
        ),
        (
            "2024/716",
            "20260100",
            "2026/100",
            dt.date(2026, 1, 29),
            dt.date(2026, 2, 1),
            "cbadaa49625462664d348e9e49df3fabedee2a95b9386dfe2ef00030dc9b9cb2",
        ),
    ),
)
def test_actual_exact_embedded_selector_prepares_plan_with_conserved_selection(
    monkeypatch,
    parent_id: str,
    version_tag: str,
    expected_amendment_id: str,
    expected_cutoff: dt.date,
    expected_effective: dt.date,
    expected_oracle_digest: str,
) -> None:
    """Ordinary exact-selector plan path conserves one archived source selection.

    Pins current cache-only selection facts for these parents. Does not claim
    replay/PIT authority, public cutover, or corpus-wide completeness.
    """
    from lawvm.finland.corrigendum import extract_inline_corrections
    from lawvm.finland.helpers import _fi_label_postprocessor
    from lawvm.finland.ops import get_replay_profile
    from lawvm.finland.replay_pipeline import prepare_replay_plan
    from lawvm.finland.transparent_store import TransparentCorpusStore

    assert expected_cutoff != expected_effective

    corpus = get_corpus_store(readonly=True)
    try:
        if type(corpus) is not TransparentCorpusStore or not corpus._cache_only:
            raise AssertionError(
                "expected the standard readonly cache-only Finlex corpus store"
            )
        index_path = amendment_index._default_cache_csv()
        def _refuse_index_mutation(*_args, **_kwargs):
            raise AssertionError(
                "refusing amendment-index rebuild/write during selection"
            )

        for owner_name in (
            "_amendment_index_cache_lock",
            "build_amendment_index",
            "_write_amendment_index_cache",
            "_write_cache_meta_atomic",
        ):
            monkeypatch.setattr(
                amendment_index, owner_name, _refuse_index_mutation
            )

        assert index_path.is_file(), "existing amendment index is required"
        assert index_path.with_suffix(".meta.json").is_file(), (
            "existing amendment-index freshness metadata is required"
        )
        source_fingerprint = amendment_index._corpus_source_fingerprint(corpus)
        assert source_fingerprint is not None
        assert amendment_index._amendment_index_cache_is_current(
            index_path, source_fingerprint
        ), "stale amendment index must not be rebuilt by this test"

        selector = ConsolidatedArtifactSelector.exact_embedded_version(version_tag)
        oracle_ctx = get_consolidated_oracle_context(parent_id, corpus, selector)
        if not oracle_ctx.locator:
            raise AssertionError(
                f"exact embedded oracle context missing locator for {parent_id}"
            )
        assert oracle_ctx.version_tag == version_tag
        assert oracle_ctx.oracle_version_amendment_id == expected_amendment_id
        assert oracle_ctx.cutoff_date == expected_cutoff
        oracle_bytes = corpus.read_locator(oracle_ctx.locator)
        if type(oracle_bytes) is not bytes:
            raise AssertionError(
                f"cache-only store lacks oracle bytes for {oracle_ctx.locator}"
            )
        oracle_digest = hashlib.sha256(oracle_bytes).hexdigest()
        assert oracle_digest == oracle_ctx.manifestation_digest
        # The pin binds the manifestation OBSERVED for this locator — a span in
        # the archive's own locator_span lineage — never "whatever bytes are
        # current". Upstream consolidated republication legitimately advances
        # the current manifestation; the retained observation must stay
        # byte-exact and bound to this locator (evidence, not authority).
        farchive = getattr(corpus, "_archive", None)
        assert farchive is not None
        spans = farchive.history(oracle_ctx.locator)
        pin_span = next(
            (span for span in spans if span.digest == expected_oracle_digest),
            None,
        )
        assert pin_span is not None, (
            "retained oracle witness manifestation absent from archive locator lineage"
        )
        retained_bytes = farchive.read(expected_oracle_digest)
        assert type(retained_bytes) is bytes
        assert hashlib.sha256(retained_bytes).hexdigest() == expected_oracle_digest
        open_heads = [span for span in spans if span.observed_until is None]
        assert len(open_heads) == 1
        head = open_heads[0]
        if head.digest != expected_oracle_digest:
            # Republication drift: the pin must name the retained span the
            # current head displaced — any earlier retained generation is a
            # different witness. The checked attempt then consumes the pinned
            # manifestation, not the live head.
            assert pin_span.observed_until == head.observed_from, (
                "pinned span is not the retained manifestation the current "
                "head displaced"
            )
            temporal_bytes = farchive.get(
                oracle_ctx.locator, at=pin_span.observed_from
            )
            assert type(temporal_bytes) is bytes
            assert hashlib.sha256(temporal_bytes).hexdigest() == (
                expected_oracle_digest
            )
            pinned_corpus = TransparentCorpusStore(
                PinnedManifestationArchive(
                    farchive,
                    pinned_locator=oracle_ctx.locator,
                    pinned_at=pin_span.observed_from,
                ),
                cache_only=True,
            )
            pinned_ctx = get_consolidated_oracle_context(
                parent_id, pinned_corpus, selector
            )
            assert pinned_ctx.manifestation_digest == expected_oracle_digest
            assert pinned_ctx.locator == oracle_ctx.locator
            assert pinned_ctx.version_tag == oracle_ctx.version_tag
            assert pinned_ctx.oracle_version_amendment_id == (
                oracle_ctx.oracle_version_amendment_id
            )
            assert pinned_ctx.cutoff_date == oracle_ctx.cutoff_date
            corpus = pinned_corpus

        observed_selections: list[sel.ApplicableAmendmentSelection] = []
        observed_candidate_reads: list[
            tuple[
                tuple[sel.AmendmentSelectionCandidate, ...],
                tuple[sel.AmendmentSourcePathology, ...],
            ]
        ] = []
        observed_resolutions: list[
            tuple[
                sel.AmendmentSelectionResolution,
                tuple[sel.AmendmentSourcePathology, ...],
            ]
        ] = []
        real_select = sel.select_applicable_amendments
        real_read_candidates = sel._read_amendment_candidates

        def observe_candidate_read(*args, **kwargs):
            result = real_read_candidates(*args, **kwargs)
            observed_candidate_reads.append(result)
            return result

        def observe_select(*args, **kwargs):
            selection = real_select(*args, **kwargs)
            observed_selections.append(selection)
            return selection

        monkeypatch.setattr(sel, "_read_amendment_candidates", observe_candidate_read)
        monkeypatch.setattr(sel, "select_applicable_amendments", observe_select)

        def production_resolver(
            resolved_parent_id: str,
            resolved_mode: sel.ReplaySelectionMode,
            *,
            corpus: CorpusStore | None = None,
            residuals_out: list[sel.AmendmentSourcePathology] | None = None,
            apply_source_corrections: bool = True,
        ) -> sel.AmendmentSelectionResolution:
            resolution = sel.resolve_applicable_amendment_records(
                resolved_parent_id,
                resolved_mode,
                corpus=corpus,
                selector=selector,
                residuals_out=residuals_out,
                apply_source_corrections=apply_source_corrections,
            )
            observed_resolutions.append((resolution, tuple(residuals_out or ())))
            return resolution

        def production_oracle_suspect(
            resolved_parent_id,
            resolved_corpus=None,
            *,
            lang="fin",
            effective_date_language=None,
        ):
            return get_consolidated_oracle_suspect(
                resolved_parent_id,
                corpus=resolved_corpus,
                selector=selector,
                lang=lang,
                effective_date_language=effective_date_language,
            )

        plan = prepare_replay_plan(
            parent_id,
            mode="official_consolidation",
            strict_profile=None,
            corpus=corpus,
            stop_before="",
            label_postprocessor=_fi_label_postprocessor,
            get_replay_profile=get_replay_profile,
            resolve_applicable_amendment_records=production_resolver,
            get_consolidated_oracle_suspect=production_oracle_suspect,
            extract_inline_corrections=extract_inline_corrections,
            include_attachment_supplements=False,
        )

        assert len(observed_selections) == 1
        # The checked selector at resolve_applicable_amendment_records performs
        # a second, independent candidate enumeration; both reads must agree.
        assert len(observed_candidate_reads) == 2
        assert observed_candidate_reads[0] == observed_candidate_reads[1]
        assert len(observed_resolutions) == 1
        selection = observed_selections[0]
        candidates, acquisition_residuals = observed_candidate_reads[0]
        resolution, resolver_residuals = observed_resolutions[0]
        assert Counter(candidate.amendment_id for candidate in candidates) == (
            Counter(record["statute_id"] for record in selection.records)
            + Counter(rejected.item.amendment_id for rejected in selection.out_of_scope)
        )
        assert selection.residuals == acquisition_residuals
        assert selection.cutoff_date == expected_cutoff
        assert selection.oracle_version_amendment_id == expected_amendment_id
        assert selection.residuals == ()
        selected_ids = [record["statute_id"] for record in selection.records]
        assert selected_ids == [expected_amendment_id]
        assert plan.amendment_ids == selected_ids
        assert plan.amendment_records == resolution.records
        assert plan.amendment_records == [dict(record) for record in selection.records]
        assert plan.cutoff_date == expected_cutoff
        assert plan.oracle_version_amendment_id == expected_amendment_id
        assert tuple(plan.amendment_selection_residuals) == resolver_residuals

        selected_record = selection.records[0]
        assert selected_record["effective_date"] == expected_effective.isoformat()
        assert selected_record["effective_date"] != expected_cutoff.isoformat()
        qualification = selected_record["effective_date_qualification"]
        assert qualification is not None
        assert qualification["qualification_status"] == "qualified"
        assert qualification["reason_code"] == "fi_entry_into_force_fixed_date_v1"
        authority = qualification["authority"]
        assert authority is not None
        assert authority["effective_date"] == expected_effective.isoformat()
    finally:
        corpus.close()

def _scope_stale_known_missing_registry(monkeypatch) -> None:
    """Known separately-owned defect (not this repair): the canonical archive
    now holds parseable sources that data/finland/known_missing_sources.txt
    still declares missing (1938/83, 2026/174, 2026/183), so the registry
    validator refuses inside the real scan lane. The patch below is scoped to
    that pre-existing stale-registry fact only; full production qualification
    still awaits registry re-adjudication by the data owner."""
    from lawvm.finland.transparent_store import TransparentCorpusStore

    monkeypatch.setattr(
        TransparentCorpusStore,
        "validate_known_missing_source_registry",
        lambda self: None,
    )


def test_real_multi_edge_candidate_conserved_single_record(monkeypatch) -> None:
    """1993/1235 attests 1992/1535 through two edge channels (oracle +
    source_vts). Enumeration must emit one record while conserving every raw
    evidence edge, and the checker must agree."""
    _scope_stale_known_missing_registry(monkeypatch)
    corpus = get_corpus_store()
    result = sel.select_applicable_amendments(
        "1992/1535", "legal_pit", corpus=corpus
    )
    rows = [r for r in result.records if r["statute_id"] == "1993/1235"]
    assert len(rows) == 1
    assert rows[0]["evidence_edge_kinds"] == [
        "oracle_amendedBy",
        "source_vts_explicit",
    ]
    assert isinstance(
        sel.check_finland_applicable_amendment_selection(
            result, corpus=corpus, parent_id="1992/1535", mode="legal_pit"
        ),
        sel.ApplicableAmendmentSelectionCheckAgreement,
    )


def test_real_materially_different_work_unaffected(monkeypatch) -> None:
    _scope_stale_known_missing_registry(monkeypatch)
    corpus = get_corpus_store()
    result = sel.select_applicable_amendments(
        "2023/127", "legal_pit", corpus=corpus
    )
    assert all("evidence_edge_kinds" in r for r in result.records)
    assert isinstance(
        sel.check_finland_applicable_amendment_selection(
            result, corpus=corpus, parent_id="2023/127", mode="legal_pit"
        ),
        sel.ApplicableAmendmentSelectionCheckAgreement,
    )


def test_same_kind_multiplicity_and_forged_dup_refused(monkeypatch) -> None:
    """Raw edge multiplicity (including same-kind rows) is conserved on the
    receipt; a forged duplicated record still trips duplicate_record."""
    amendment_id = "2026/234"
    parent_id = "2014/1444"
    corpus = get_corpus_store()
    assert corpus.read_source(amendment_id) is not None
    monkeypatch.setattr(
        sel, "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )
    monkeypatch.setattr(
        sel, "amendment_child_edges_by_parent",
        lambda: {parent_id: [(amendment_id, "oracle_amendedBy")] * 2},
    )
    candidates, _ = sel._read_amendment_candidates(parent_id, corpus)
    assert candidates[0].evidence_edge_kinds == (
        "oracle_amendedBy",
        "oracle_amendedBy",
    )

    monkeypatch.undo()
    _scope_stale_known_missing_registry(monkeypatch)
    corpus2 = get_corpus_store()
    result = sel.select_applicable_amendments(
        "1992/1535", "legal_pit", corpus=corpus2
    )
    forged = replace(result, records=result.records + (result.records[0],))  # noqa: E501
    check = sel.check_finland_applicable_amendment_selection(
        forged, corpus=corpus2, parent_id="1992/1535", mode="legal_pit"
    )
    assert "duplicate_record" in getattr(check, "codes", ())

def test_evidence_receipt_reaches_source_adjudication_via_real_plan(
    monkeypatch,
) -> None:
    """Genuine production seam: a real ``prepare_replay_plan`` plan feeds the
    actual ``build_source_adjudication`` constructor used at
    ``replay_product_assembly.py``'s assembly seam — the receipt reaches
    ``SourceAdjudication.lineage`` with no replay_meta_out sink.

    Honest bound (not overclaimed): the full ``replay_xml`` production path
    for 1992/1535 is blocked earlier by an unrelated pre-existing guard —
    ``UnrepresentableSubjectError
    EXECUTION_SUBJECT_UNPROJECTED_RUNNER_INPUT`` inside
    ``process_frontend_normalization`` composite-op projection — so this test
    exercises the real typed plan + real adjudication constructor rather than
    claiming a completed product assembly. The six-field checkpoint digest is
    unchanged; the receipt is retained evidence, not digest-bound fact.
    """
    from lawvm.finland.corpus import get_consolidated_oracle_suspect
    from lawvm.finland.corrigendum import extract_inline_corrections
    from lawvm.finland.helpers import _fi_label_postprocessor
    from lawvm.finland.ops import get_replay_profile
    from lawvm.finland.replay_pipeline import prepare_replay_plan
    from lawvm.finland.source_adjudication import build_source_adjudication

    _scope_stale_known_missing_registry(monkeypatch)
    corpus = get_corpus_store()
    plan = prepare_replay_plan(
        "1992/1535",
        mode="legal_pit",
        strict_profile=None,
        corpus=corpus,
        stop_before="",
        label_postprocessor=_fi_label_postprocessor,
        get_replay_profile=get_replay_profile,
        resolve_applicable_amendment_records=(
            sel.resolve_applicable_amendment_records
        ),
        get_consolidated_oracle_suspect=get_consolidated_oracle_suspect,
        extract_inline_corrections=extract_inline_corrections,
    )
    adjudication = build_source_adjudication(
        "1992/1535",
        "legal_pit",
        cutoff_date=plan.cutoff_date.isoformat() if plan.cutoff_date else "",
        oracle_version_amendment_id=plan.oracle_version_amendment_id or "",
        oracle_suspect=plan.oracle_suspect or "",
        lineage=plan.amendment_records,
    )
    row = next(
        r for r in adjudication.lineage if r["statute_id"] == "1993/1235"
    )
    assert list(row["evidence_edge_kinds"]) == [
        "oracle_amendedBy",
        "source_vts_explicit",
    ]



def test_edge_receipt_preserves_kind_order_and_multiplicity(monkeypatch) -> None:
    """One linear grouping pass conserves every raw edge row in index order —
    including same-kind repeats — without per-amendment rescans."""
    amendment_id = "2026/234"
    parent_id = "2014/1444"
    corpus = get_corpus_store()
    assert corpus.read_source(amendment_id) is not None
    monkeypatch.setattr(
        sel, "amendment_children_by_parent",
        lambda: {parent_id: [amendment_id]},
    )
    monkeypatch.setattr(
        sel, "amendment_child_edges_by_parent",
        lambda: {
            parent_id: [
                (amendment_id, "source_vts_explicit"),
                (amendment_id, "oracle_amendedBy"),
                (amendment_id, "oracle_amendedBy"),
            ]
        },
    )
    candidates, _ = sel._read_amendment_candidates(parent_id, corpus)
    assert candidates[0].evidence_edge_kinds == (
        "source_vts_explicit",
        "oracle_amendedBy",
        "oracle_amendedBy",
    )
