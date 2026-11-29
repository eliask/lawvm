"""Estonian item directives in a regulation without a numbered section."""
from lawvm.estonia.grafter import parse_ee_amendment_ops
from lawvm.core.semantic_types import StructuralAction
from lawvm.replay_adjudication import CompileAdjudication


def _inline_directive_xml(*, target_title: str = "Test Target Määrus") -> bytes:
    """Build a minimal EE muutmismaärus amendment whose directive lives in
    a ``<sisuTekst>`` block directly under ``<sisu>``, no ``<paragrahv>``
    wrapper. Carries a ``täiendatakse punktiga 12 järgmises sõnastuses:``
    directive."""
    return (
        '<oigusakt xmlns="muutmismaarus_1_10.02.2010" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<metaandmed><globaalID>EE_INLINE_TEST</globaalID>"
        "<dokumentLiik>muutmismaarus</dokumentLiik></metaandmed>"
        "<aktinimi><nimi><pealkiri>Test amendment</pealkiri></nimi></aktinimi>"
        "<sisu>"
        "<preambul><tavatekst>Määrus kehtestatakse seaduse § 1 alusel."
        "</tavatekst></preambul>"
        '<sisuTekst><tavatekst>'
        f"Test Target Ministri määrust nr 1 „{target_title}” täiendatakse"
        " punktiga 12 järgmises sõnastuses:"
        '«12) meede 3.1 „Ühistegevused” tegevus „Ühisinvesteeringud”.»'
        "</tavatekst></sisuTekst>"
        "</sisu>"
        "</oigusakt>"
    ).encode()


def test_inline_item_without_the_cited_original_retains_the_directive() -> None:
    (op,) = parse_ee_amendment_ops(
        _inline_directive_xml(),
        source_id="ee/test-inline-directive",
        target_title="Test Target Määrus",
    )
    assert (op.action, op.target.path, op.witness_rule_id) == (
        StructuralAction.META, (), "ee_target_section_missing",
    )
    assert 'punktiga 12' in op.raw_text
    assert '„Ühisinvesteeringud”' in op.raw_text


def test_inline_directive_handler_not_fires_for_empty_sisu() -> None:
    """Negative: an amendment with empty ``<sisu>`` should NOT trigger
    the inline-directive handler — the old-format options should
    continue to handle or reject it without interference."""
    xml = (
        b'<oigusakt xmlns="muutmismaarus_1_10.02.2010">'
        b"<metaandmed><globaalID>EMPTY</globaalID></metaandmed>"
        b"<aktinimi><nimi><pealkiri>Empty</pealkiri></nimi></aktinimi>"
        b"<sisu></sisu></oigusakt>"
    )
    adj: list[CompileAdjudication] = []
    ops = parse_ee_amendment_ops(
        xml,
        source_id="ee/empty-test",
        target_title="Test Target Määrus",
        adjudications_out=adj,
    )
    # Handler must not have produced any ops for empty sisu.
    assert ops == [], (
        f"Expected no ops from empty sisu; got {len(ops)} ops"
    )
