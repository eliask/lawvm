"""Every Norway unstructured lead no lowering family consumes is a residual.

The amendment-verb grader only sets severity: a lead with a recognized verb
blocks, one without is recorded and still refused under strict. A lead that
only names the act the following changes amend is consumed as routing context.
"""

from pathlib import Path

import pytest

from lawvm.core.adjudication_evidence import adjudication_finding_evidence_rows
from lawvm.norway.grafter import iter_no_document_change_ops
from lawvm.norway.sources import is_no_farchive_path, load_no_amendment_bytes, resolve_no_source_path
from lawvm.replay_adjudication import CompileAdjudication


def _doc(*children: str, changed: tuple[str, ...] = ()) -> bytes:
    changed_block = ""
    if changed:
        items = "".join(f"<li>{ref}</li>" for ref in changed)
        changed_block = f'<dd class="changesToDocuments"><ul>{items}</ul></dd>'
    return (
        '<?xml version="1.0" encoding="utf-8"?><html lang="nb"><body>'
        f'{changed_block}<main><section data-name="kapI">{"".join(children)}</section></main></body></html>'
    ).encode()


def _compile(xml: bytes, source_id: str = "no/lovtid/2021-06-18-107"):
    adjudications: list[CompileAdjudication] = []
    grouped = iter_no_document_change_ops(xml, source_id, adjudications_out=adjudications)
    return grouped, adjudications


def _grade(item: CompileAdjudication) -> str:
    return str(item.detail["operative_grade"])


def test_lead_without_recognized_verb_is_recorded_and_strict_refused() -> None:
    xml = _doc('<article class="defaultP">§ 5 fell bort.</article>', changed=("lov/2005-06-17-67",))

    grouped, adjudications = _compile(xml)

    assert grouped == []
    [row] = adjudications
    assert row.kind == "no_parse_unstructured_lead_unmatched"
    assert row.blocking is False
    assert row.detail["strict_disposition"] == "block"
    assert _grade(row) == "verb_unrecognized"
    assert row.detail["source_excerpt"] == "§ 5 fell bort."
    assert row.detail["base_id"] == "no/lov/2005-06-17-67"


def test_nynorsk_repeal_lead_is_a_blocking_residual() -> None:
    xml = _doc('<article class="defaultP">§ 16-12 vert oppheva.</article>', changed=("lov/2005-06-17-67",))

    grouped, adjudications = _compile(xml)

    assert grouped == []
    [row] = adjudications
    assert row.kind == "no_parse_unstructured_lead_unmatched"
    assert row.blocking is True
    assert _grade(row) == "operative_verb"


def test_document_text_outside_amendment_groups_is_one_declared_skip() -> None:
    # A new act's own body: no act resolved, no amendment verb.
    xml = _doc(
        '<article class="legalP">Departementet kan gi forskrift om gjennomføringen.</article>',
        '<article class="legalP">Loven gjelder fra den tid Kongen bestemmer.</article>',
    )

    grouped, adjudications = _compile(xml)

    assert grouped == []
    [row] = adjudications
    assert row.kind == "no_parse_unstructured_new_act_body_skipped"
    assert row.blocking is False
    assert row.detail["strict_disposition"] == "record"
    assert row.detail["lead_count"] == 2
    assert list(row.detail["lead_indexes"]) == [0, 1]


def test_unrouted_instruction_outside_amendment_groups_stays_a_residual() -> None:
    xml = _doc(
        '<article class="legalP">Departementet kan gi forskrift om gjennomføringen.</article>',
        '<article class="defaultP">I følgjande lovføresegner vert «fylkesmannen» endra til «statsforvaltaren»:</article>',
    )

    _grouped, adjudications = _compile(xml)

    assert [(row.kind, row.blocking) for row in adjudications] == [
        ("no_parse_unstructured_lead_base_unresolved", True),
        ("no_parse_unstructured_new_act_body_skipped", False),
    ]


def test_act_intro_lead_is_routing_context_not_a_residual() -> None:
    xml = _doc(
        '<article class="legalP">I lov 4. juli 2003 nr. 80 om introduksjonsordning gjøres følgende endringer:</article>',
        '<article class="defaultP">§ 5 oppheves.</article>',
    )

    grouped, adjudications = _compile(xml)

    assert [(base, [str(op.target.path) for op in ops]) for base, ops in grouped] == [
        ("no/lov/2003-07-04-80", [str((("section", "5"),))])
    ]
    assert adjudications == []


def test_repeated_identical_lead_is_two_addressable_residuals() -> None:
    # The same sentence twice in one amendment group is two input units; each
    # residual names its position so the evidence projection keeps both.
    xml = _doc(
        '<article class="defaultP">Departementet kan gi forskrift om gjennomføringen.</article>',
        '<article class="defaultP">Departementet kan gi forskrift om gjennomføringen.</article>',
        changed=("lov/2005-06-17-67",),
    )

    _grouped, adjudications = _compile(xml)

    assert [row.detail["lead_index"] for row in adjudications] == [0, 1]
    rows = adjudication_finding_evidence_rows(
        adjudications, frontend_id="norway", base_id="no/lov/2005-06-17-67", as_of="2021-07-01"
    )
    assert len({row.finding_id for row in rows}) == 2


def _no_archive() -> Path | None:
    candidate = resolve_no_source_path()
    return candidate if candidate.exists() and is_no_farchive_path(candidate) else None


_ARCHIVE = _no_archive()


@pytest.mark.skipif(_ARCHIVE is None, reason="norway.farchive not available")
@pytest.mark.parametrize(
    ("source_id", "lead", "blocking"),
    [
        # Nynorsk repeal of skattebetalingslova § 16-12; the former verb list
        # required ``vert gjort`` and dropped this lead without a record.
        ("no/lovtid/2021-06-18-107", "§ 16-12 vert oppheva.", True),
        # Number substitution scoped below the act; no lowering family owns it.
        ("no/lovtid/2003-06-20-54", "I § 3-4 tredje ledd skal tallet «150» erstattes med «160».", True),
    ],
)
def test_real_unconsumed_lead_is_recorded(source_id: str, lead: str, blocking: bool) -> None:
    assert _ARCHIVE is not None
    xml = load_no_amendment_bytes(source_id, _ARCHIVE)
    assert xml is not None

    _grouped, adjudications = _compile(xml, source_id)

    rows = [item for item in adjudications if item.detail.get("source_excerpt") == lead]
    assert [(row.kind, row.blocking) for row in rows] == [("no_parse_unstructured_lead_unmatched", blocking)]
    assert rows[0].detail["strict_disposition"] == "block"
