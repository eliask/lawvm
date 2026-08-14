"""Source/checkpoint supplementary projection tests."""

from __future__ import annotations

from lawvm.japan.house_text import JPHouseManifestation, parse_house_manifestation
from lawvm.japan.law_xml import JPLawDocument, parse_japanese_law_xml
from lawvm.japan.models import JPRevisionId
from lawvm.japan.supplementary import (
    admit_house_supplementary_projection,
    parse_house_supplementary_effects,
    project_house_supplementary_to_checkpoint,
)


_LAW_ID = "401AC0000000001"
_REVISION = JPRevisionId.parse(f"{_LAW_ID}_20240101_506AC0000000003")
_SENTENCE = "この法律は、令和六年一月一日から施行する。"


def _house() -> JPHouseManifestation:
    return parse_house_manifestation(
        (
            "<html><body><p>附則</p>"
            f"<p>{_SENTENCE}</p></body></html>"
        ).encode(),
        locator="jp://source/house/supplementary.html",
        artifact_id="house-supplementary",
    )


def _checkpoint(*, duplicate: bool = False, sentence: str = _SENTENCE) -> JPLawDocument:
    extra = (
        f"<SupplProvision><SupplProvisionLabel>附則</SupplProvisionLabel>"
        f"<Article Num='1'><Paragraph><ParagraphSentence>{sentence}"
        "</ParagraphSentence></Paragraph></Article></SupplProvision>"
    )
    duplicate_extra = extra if duplicate else ""
    raw = (
        "<Law Era='R' Year='6' Num='1' LawType='Act' Lang='ja'>"
        "<LawNum>令和六年法律第一号</LawNum><LawTitle>試験法</LawTitle>"
        "<LawBody><MainProvision><Article Num='1'><Paragraph>"
        "<ParagraphSentence>本文。</ParagraphSentence></Paragraph></Article>"
        "</MainProvision>"
        f"{extra}{duplicate_extra}</LawBody></Law>"
    ).encode()
    return parse_japanese_law_xml(
        raw,
        law_id=_LAW_ID,
        revision_id=_REVISION,
        source_locator="jp://law/401/revision/checkpoint.xml",
    )


def test_supplementary_projection_binds_exact_checkpoint_node() -> None:
    manifestation = _house()
    source = parse_house_supplementary_effects(manifestation)
    assert source.value is not None
    checkpoint = _checkpoint()

    result = project_house_supplementary_to_checkpoint(source.value, checkpoint)

    assert result.value is not None
    assert result.value.complete
    assert result.value.matched_count == 1
    assert result.value.bindings[0].checkpoint_source_path
    assert result.coverage.is_clean
    assert result.value.replay_authorized is False


def test_supplementary_projection_retains_missing_text_as_blocking() -> None:
    source = parse_house_supplementary_effects(_house()).value
    assert source is not None
    result = project_house_supplementary_to_checkpoint(
        source,
        _checkpoint(sentence="この法律は、令和六年二月一日から施行する。"),
    )

    assert result.value is not None
    assert not result.value.complete
    assert result.value.unmatched_effect_ids
    assert result.residuals[0].kind == "japan_supplementary_projection_missing"
    assert result.has_blocking_residual


def test_supplementary_projection_refuses_duplicate_checkpoint_matches() -> None:
    source = parse_house_supplementary_effects(_house()).value
    assert source is not None
    result = project_house_supplementary_to_checkpoint(source, _checkpoint(duplicate=True))

    assert result.value is not None
    assert result.value.ambiguous_effect_ids
    assert result.residuals[0].kind == "japan_supplementary_projection_ambiguous"
    assert result.value.replay_authorized is False


def test_supplementary_projection_admission_requires_complete_subject_bound_profile() -> None:
    source = parse_house_supplementary_effects(_house())
    checkpoint = _checkpoint()
    projection = project_house_supplementary_to_checkpoint(source.value, checkpoint)

    admitted = admit_house_supplementary_projection(
        source,
        projection,
        checkpoint,
        expected_law_id=_LAW_ID,
    )

    assert not admitted.residuals
    assert admitted.value.status == "admitted"
    assert admitted.value.effect_ids == admitted.value.binding_effect_ids
    assert admitted.value.replay_authorized is False
    assert admitted.coverage.is_clean


def test_supplementary_projection_admission_retains_incomplete_source_or_binding() -> None:
    source = parse_house_supplementary_effects(_house())
    checkpoint = _checkpoint(sentence="この法律は、令和六年二月一日から施行する。")
    projection = project_house_supplementary_to_checkpoint(source.value, checkpoint)

    admitted = admit_house_supplementary_projection(
        source,
        projection,
        checkpoint,
        expected_law_id=_LAW_ID,
    )

    assert admitted.value.status == "blocked"
    assert any(
        item.kind == "japan_supplementary_projection_not_admitted"
        for item in admitted.residuals
    )
    assert admitted.value.replay_authorized is False


def test_supplementary_projection_admission_rejects_checkpoint_subject_drift() -> None:
    source = parse_house_supplementary_effects(_house())
    checkpoint = _checkpoint()
    projection = project_house_supplementary_to_checkpoint(source.value, checkpoint)

    admitted = admit_house_supplementary_projection(
        source,
        projection,
        checkpoint,
        expected_law_id="402AC0000000002",
    )

    assert admitted.value.status == "blocked"
    assert any(
        item.kind == "japan_supplementary_projection_checkpoint_identity_mismatch"
        for item in admitted.residuals
    )
