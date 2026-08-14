from __future__ import annotations

from lawvm.poland.amendment_census import (
    PLFormulaFamily,
    census_poland_amendment_html,
)


def test_amendment_census_accounts_for_parsed_and_residual_units() -> None:
    html = """
    <html><body>
      <div class='unit unit_arti' id='arti_1'>
        <span>Art. 5 otrzymuje brzmienie: Art. 5. Nowa.</span>
      </div>
      <div class='unit unit_arti' id='arti_2'>
        <span>zmienia się według przyszłego komunikatu.</span>
      </div>
    </body></html>
    """.encode("utf-8")
    observations, residuals = census_poland_amendment_html(
        html,
        publication_id="DU/2025/1",
        source_locator="html",
    )
    assert len(observations) == 1
    assert observations[0].family is PLFormulaFamily.REPLACE_UNIT
    assert len(residuals) == 1
    assert "komunikatu" in residuals[0].source_text


def test_amendment_census_decodes_utf8_before_html_text_extraction() -> None:
    html = """
    <html><body>
      <div class='unit unit_arti' id='arti_1'>Sposób nieobjęty parserem.</div>
    </body></html>
    """.encode("utf-8")
    observations, residuals = census_poland_amendment_html(
        html,
        publication_id="DU/2025/2",
        source_locator="html",
    )
    assert not observations
    assert len(residuals) == 1
    assert "Sposób" in residuals[0].source_text
    assert "SposÃ³b" not in residuals[0].source_text


def test_amendment_census_records_advanced_temporal_shape_separately() -> None:
    html = """
    <html><body>
      <div class='unit unit_arti' id='arti_1'>
        Art. 5 otrzymuje brzmienie: Art. 5. Przepis traci moc z dniem 2026-03-01.
      </div>
    </body></html>
    """.encode("utf-8")
    observations, residuals = census_poland_amendment_html(
        html,
        publication_id="DU/2025/3",
        source_locator="html",
    )

    assert not residuals
    assert observations[0].advanced_temporal_shape == "expiry"
    assert observations[0].to_jsonable()["replay_authorized"] is False
