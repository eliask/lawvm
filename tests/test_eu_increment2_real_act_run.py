"""Formex lowering regressions for real ACT-root amender shapes."""

import os
from pathlib import Path

import pytest

from lawvm.core.semantic_types import StructuralAction
from lawvm.eu.fmx4_amendment_grammar import lower_amending_act

FIXTURES = Path(__file__).parent / "eu" / "fixtures"
BASE_CELEX = "32016R0044"

# --------------------------------------------------------------------------- #
# Real ACT-root whole-article REPLACE (QUOT.S wrapper, no double-count)        #
# --------------------------------------------------------------------------- #


def _act_root() -> bytes:
    return (FIXTURES / "amending_act_root_real_excerpt.fmx4.xml").read_bytes()


def test_act_root_whole_article_replace_captures_quot_s_payload() -> None:
    """The real 32017R0488 shape: whole-article REPLACE whose replacement body is
    a nested <ARTICLE> in a QUOT.S wrapper. The payload must be captured and the
    nested ARTICLE must NOT be counted as its own instruction."""
    r = lower_amending_act(
        _act_root(), "32017R0488", base_celex=BASE_CELEX, effective="2017-03-23"
    )
    # 2 ENACTING.TERMS instructions (the replace + the entry-into-force clause) —
    # NOT 3 (the nested replacement ARTICLE inside QUOT.S is pruned).
    assert r.instruction_count == 2
    assert r.covered_count == 1
    op = r.ops[0]
    assert op.action == StructuralAction.REPLACE
    assert op.witness_rule_id == "EU_FMX4.WHOLE_ARTICLE_REPLACE"
    assert str(op.target) == "article:21"  # base coordinate, not amending Art 1
    assert op.payload is not None
    # The QUOT.S payload (the new Article 21 body) is captured.
    assert "Security Council" in op.payload.text


def test_act_root_no_double_count_of_quoted_replacement_body() -> None:
    """Regression for the real-bytes double-count: only the genuine amending
    ARTICLEs are instructions; quoted replacement bodies are pruned."""
    r = lower_amending_act(_act_root(), "32017R0488", base_celex=BASE_CELEX)
    # The single typed residual is the entry-into-force boilerplate (Increment 4
    # types it non_amending_provision — it cannot touch the base act), NOT a
    # spurious "instruction" from the nested replacement article.
    residual = [
        d
        for d in r.diagnostics
        if d.rule_id
        in (
            "eu_fmx4_grammar_uncovered_instruction",
            "eu_fmx4_grammar_non_amending_provision",
        )
    ]
    assert len(residual) == 1
    assert "enter into force" in residual[0].source_excerpt.lower()


# --------------------------------------------------------------------------- #
# Real INDIRECT annex amendment ("amended/replaced as set out in the Annex")   #
# --------------------------------------------------------------------------- #


def _indirect_annex() -> bytes:
    return (FIXTURES / "amending_indirect_annex_excerpt.fmx4.xml").read_bytes()


def test_indirect_annex_members_are_accounted_for() -> None:
    r = lower_amending_act(_indirect_annex(), "32017R0489", base_celex=BASE_CELEX)
    assert [str(op.target) for op in r.ops] == ["@supplements annex:III"]
    assert r.ops[0].payload is not None
    assert r.ops[0].payload.text == "List replacing Annex III: Entry A; Entry B."
    assert [(d.rule_id, str(d.target)) for d in r.diagnostics] == [
        ("eu_fmx4_grammar_annex_indirect_instructions", "@supplements annex:II"),
        ("eu_fmx4_grammar_annex_indirect_instructions", "@supplements annex:VI"),
        ("eu_fmx4_grammar_annex_as_set_out_target_unresolved", "None"),
        ("eu_fmx4_grammar_non_amending_provision", "None"),
    ]
    assert r.instruction_count == r.covered_count + len(r.diagnostics) == 5


def test_numbered_point_conserves_indirect_annex_members() -> None:
    fmx = b"""<ACT><ENACTING.TERMS><ARTICLE><TI.ART>Article 1</TI.ART><ALINEA>
      <P>Regulation (EU) 2016/44 is amended as follows:</P>
      <LIST><ITEM><NP><NO.P>(1)</NO.P><TXT>
        Annexes II and VI are amended as set out in the Annex to this Regulation.
      </TXT></NP></ITEM></LIST>
    </ALINEA></ARTICLE></ENACTING.TERMS></ACT>"""
    r = lower_amending_act(fmx, "32017R0001", base_celex=BASE_CELEX)
    assert r.ops == []
    assert [(d.rule_id, str(d.target)) for d in r.diagnostics] == [
        ("eu_fmx4_grammar_annex_indirect_instructions", "@supplements annex:II"),
        ("eu_fmx4_grammar_annex_indirect_instructions", "@supplements annex:VI"),
    ]
    assert r.instruction_count == 2


# --------------------------------------------------------------------------- #
# Grafter ALINEA text recovery (goal 3: the re-examined Increment-1 residual)   #
# --------------------------------------------------------------------------- #


def test_grafter_recovers_parag_alinea_article_text() -> None:
    """Goal 3 re-examination, with evidence. The real FMX4 article body is
    <ARTICLE><PARAG><ALINEA>text — the Increment-1 grafter harvested ONLY <P>/<LIST>
    and so DROPPED all PARAG>ALINEA text (the Increment-1 "text preserved on the
    nested child" residual held ONLY for the PARAG>P fixture shape, not real bytes).
    The Increment-2 grafter harvests ALINEA — text is recovered on the paragraph
    child WITHOUT surfacing onto the section node (no duplication, conserved-apply
    unaffected, the full eu shard stays green)."""
    import tempfile
    from pathlib import Path as _P

    from lawvm.core.ir import IRNode
    from lawvm.eu.grafter import parse_eu_regulation_ir

    fmx = b"""<?xml version="1.0"?>
<ACT><TITLE><TI>t</TI></TITLE><ENACTING.TERMS>
  <ARTICLE><TI.ART>Article 2</TI.ART>
    <PARAG><NO.PARAG>1.</NO.PARAG><ALINEA>It shall be prohibited to export goods.</ALINEA></PARAG>
    <PARAG><NO.PARAG>2.</NO.PARAG><ALINEA><P>By way of derogation, the authority may grant.</P></ALINEA></PARAG>
  </ARTICLE>
</ENACTING.TERMS></ACT>"""
    with tempfile.NamedTemporaryFile(suffix=".xml", delete=True) as tf:
        tf.write(fmx)
        tf.flush()
        st = parse_eu_regulation_ir(_P(tf.name), celex="32016R0044")

    def _section(node: IRNode, lbl: str) -> IRNode | None:
        if str(node.kind) == "section" and node.label == lbl:
            return node
        for c in node.children:
            hit = _section(c, lbl)
            if hit is not None:
                return hit
        return None

    art2 = _section(st.body, "2")
    assert art2 is not None
    # No duplication: the section node's OWN text stays empty (text lives on the
    # paragraph children); consumers recurse children to read the full body. The
    # NO.PARAG sub-article lowering additionally pushes a paragraph's prose onto
    # ordered ``p`` grandchildren (so ``point`` / ``subparagraph`` amendment
    # coordinates resolve), so the body text is read by a full descendant recurse.
    assert (art2.text or "") == ""

    def _descendant_text(node: IRNode) -> str:
        parts = [node.text or ""]
        for c in node.children:
            parts.append(_descendant_text(c))
        return " ".join(p for p in parts if p)

    # Paragraph coordinates are lifted from the NO.PARAG markers.
    assert {c.label for c in art2.children} == {"1", "2"}
    body = _descendant_text(art2)
    assert "prohibited to export" in body  # ALINEA-direct
    assert "derogation" in body  # ALINEA>P


# --------------------------------------------------------------------------- #
# Networked smoke (opt-in): the SAME coverage on the LIVE acquired bytes        #
# --------------------------------------------------------------------------- #


@pytest.mark.skipif(
    os.environ.get("LAWVM_EU_NETWORK_SMOKE") != "1",
    reason="acquires live ACT-root amenders over CELLAR REST; set LAWVM_EU_NETWORK_SMOKE=1",
)
def test_live_act_root_amender_coverage_smoke() -> None:
    """Check the live ACT-root amenders retain typed annex evidence."""
    import tempfile
    from datetime import datetime, timezone

    from farchive import Farchive

    from lawvm.eu import eu_acquire

    acts = ["32017R0488", "32017R0489", "32018R0870", "32019R1163"]
    with tempfile.TemporaryDirectory() as td:
        fa_path = os.path.join(td, "act_smoke.farchive")
        for celex in acts:
            try:
                eu_acquire.acquire_celex(
                    celex,
                    fetched_at=datetime.now(timezone.utc),
                    language="eng",
                    fmt="fmx4",
                    farchive_path=fa_path,
                )
            except Exception as exc:  # noqa: BLE001 — REST may still flap
                pytest.skip(f"CELLAR REST acquisition failed for {celex}: {exc}")
        fa = Farchive(fa_path)
        try:
            total_instr = annex_gaps = 0
            for celex in acts:
                d = fa.get(f"cellar://celex/{celex}/enacted/eng/fmx4")
                if d is None:
                    pytest.skip(f"{celex} bytes absent (REST flap)")
                r = lower_amending_act(d, celex, base_celex=BASE_CELEX)
                total_instr += r.instruction_count
                annex_gaps += sum(d.target is not None for d in r.diagnostics)
                assert all(
                    op.payload is not None and op.payload.text.strip()
                    for op in r.ops
                    if op.action == StructuralAction.REPLACE
                    and op.target.root_kind() == "supplements"
                )
        finally:
            fa.close()
    assert total_instr >= 35
    assert annex_gaps >= 2
