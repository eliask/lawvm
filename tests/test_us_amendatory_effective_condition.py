"""Commencement prose that no effective-date production resolves stays pending.

A U.S. amendment whose own prose (or whose sibling Effective Date clause) states
a commencement condition the parser cannot reduce to a date must not default to
enactment.  The operation stays ``PENDING_CONDITION`` and carries the named
finding; the dry-run temporal guard then refuses it.  Payload text is not
commencement prose.
"""

from pathlib import Path

from lawvm.core.branch_authority import COMMENCED_STATUS, PENDING_CONDITION_STATUS
from lawvm.us_federal.amendatory import (
    UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID,
    lower_plaw_amendatory,
)
from lawvm.us_federal.dry_run import (
    US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID,
    build_us_dry_run,
)

_NS = "http://schemas.gpo.gov/xml/uslm"
_FIXTURES = Path(__file__).parent / "fixtures" / "us_federal"


def _plaw(body: str, *, congress: str = "116", number: str = "900") -> bytes:
    return (
        f'<lawDoc xmlns="{_NS}"><meta><congress>{congress}</congress>'
        f"<docNumber>{number}</docNumber><approvedDate>2020-01-01</approvedDate>"
        f"</meta><main>{body}</main></lawDoc>"
    ).encode()


def _strike_insert(prefix: str, new: str = "new", *, title: str = "11", section: str = "101") -> str:
    return (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        f"<content>{prefix}"
        f'<ref href="/us/usc/t{title}/s{section}">section {section} of title {title}, '
        "United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>old</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        f"“<quotedText>{new}</quotedText>”.</content></section>"
    )


def test_leaf_commencement_condition_without_a_date_stays_pending_with_finding() -> None:
    report = lower_plaw_amendatory(
        _plaw(
            _strike_insert(
                "Effective upon the termination of the national emergency declared "
                "by the President, "
            )
        )
    )
    (op,) = report.operations()
    assert op.source is not None
    assert op.source.legal_status is PENDING_CONDITION_STATUS
    assert op.source.effective == ""
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID in op.provenance_tags
    (instruction,) = report.instructions
    assert instruction.finding is not None
    assert instruction.finding.rule_id == UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID
    # The finding quotes the clause so its reader sees the condition.
    assert "termination of the national emergency" in instruction.finding.message
    assert [f.rule_id for f in report.findings] == [UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID]


def test_contingent_leaf_condition_stays_pending() -> None:
    report = lower_plaw_amendatory(
        _plaw(
            _strike_insert(
                "Contingent on the enactment of an appropriations Act for fiscal "
                "year 2021, "
            )
        )
    )
    (op,) = report.operations()
    assert op.source is not None
    assert op.source.legal_status is PENDING_CONDITION_STATUS
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID in op.provenance_tags


def test_sibling_effective_date_clause_without_a_date_reports_the_condition() -> None:
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a" role="instruction">'
        '<num value="a">(a)</num><content><ref href="/us/usc/t11/s503">Section 503 '
        "of title 11, United States Code</ref>, "
        '<amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>old</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>new</quotedText>”.</content></subsection>"
        '<subsection identifier="/us/pl/116/900/s1/b">'
        '<num value="b">(b)</num><heading>Effective Date.</heading>'
        "<content>The amendments made by this section shall take effect on the date "
        "on which the Attorney General certifies that the system is operational."
        "</content></subsection></section>"
    )
    report = lower_plaw_amendatory(_plaw(body))
    (op,) = report.operations()
    assert op.source is not None
    assert op.source.legal_status is PENDING_CONDITION_STATUS
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID in op.provenance_tags
    assert report.instructions[0].finding is not None
    assert "Attorney General certifies" in report.instructions[0].finding.message


def test_payload_commencement_words_do_not_defer_the_instruction() -> None:
    report = lower_plaw_amendatory(
        _plaw(_strike_insert("", new="an effective plan that takes effect when approved"))
    )
    (op,) = report.operations()
    assert op.source is not None
    assert op.source.legal_status is COMMENCED_STATUS
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID not in op.provenance_tags
    assert report.instructions[0].finding is None


def test_dated_leaf_commencement_keeps_its_date() -> None:
    report = lower_plaw_amendatory(_plaw(_strike_insert("Effective January 1, 2021, ")))
    (op,) = report.operations()
    assert op.source is not None
    assert op.source.effective == "2021-01-01"
    assert op.source.legal_status is COMMENCED_STATUS
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID not in op.provenance_tags


def test_dry_run_refuses_the_pending_operation_instead_of_applying_it() -> None:
    # The dry-run fixture's 15-year -> 19-year edit, with an undated leaf
    # condition.  The temporal guard is the consumer that keeps the conditional
    # text out of the in-force state.
    before = (_FIXTURES / "usc-dryrun-before.htm").read_bytes()
    after = (_FIXTURES / "usc-dryrun-after.htm").read_bytes()

    def _window(prefix: str) -> list[str]:
        body = (
            '<section identifier="/us/pl/99/2/s1"><num value="1">SEC. 1. </num>'
            f"<content>{prefix}"
            '<ref href="/us/usc/t99/s10">Section 10 of title 99, United States Code</ref>, '
            '<amendingAction type="amend">is amended</amendingAction> by '
            '<amendingAction type="delete">striking</amendingAction> '
            "“<quotedText>15-year</quotedText>” and "
            '<amendingAction type="insert">inserting</amendingAction> '
            "“<quotedText>19-year</quotedText>”.</content></section>"
        )
        report = build_us_dry_run(
            before_htm=before,
            after_htm=after,
            plaw_blobs={"PL 99-2": _plaw(body, congress="99", number="2")},
            title=99,
            before_year="2023",
            after_year="2024",
        )
        return [refusal.rule_id for refusal in report.refusals]

    assert US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID in _window(
        "Effective upon the termination of the national emergency, "
    )
    assert US_DRY_RUN_REFUSED_DEFERRED_OP_NOT_YET_EFFECTIVE_RULE_ID not in _window("")


def test_heading_naming_an_effective_date_does_not_defer_the_instruction() -> None:
    # PL 109-163 §(a) "Delayed Effective Date.—" amends a date; the heading names
    # the provision and is not a commencement condition on the amendment.
    body = (
        '<section identifier="/us/pl/116/900/s1"><num value="1">SEC. 1. </num>'
        '<subsection identifier="/us/pl/116/900/s1/a"><num value="a">(a) </num>'
        "<heading>Delayed Effective Date.—</heading>"
        '<content><ref href="/us/usc/t11/s101">Section 101 of title 11, United States '
        'Code</ref>, <amendingAction type="amend">is amended</amendingAction> by '
        '<amendingAction type="delete">striking</amendingAction> '
        "“<quotedText>2006</quotedText>” and "
        '<amendingAction type="insert">inserting</amendingAction> '
        "“<quotedText>2008</quotedText>”.</content></subsection></section>"
    )
    report = lower_plaw_amendatory(_plaw(body))
    (op,) = report.operations()
    assert op.source is not None
    assert op.source.legal_status is COMMENCED_STATUS
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID not in op.provenance_tags


def _lower_fixture(name: str, proof_title: str):
    return lower_plaw_amendatory((_FIXTURES / name).read_bytes(), proof_title=proof_title)


def test_real_pl108_176_s227a_period_end_commencement_stays_pending() -> None:
    # Exact USLM excerpt of PL 108-176 §227.  Subsection (a) reads "Effective on
    # the last day of the 7-year period beginning on the date of enactment of
    # this Act, section 44702(a) is amended by inserting ...".  No date
    # production owns "the last day of the N-year period", so the insert stays
    # pending; the unconditioned amendments in (b)-(d) stay commenced.
    report = _lower_fixture("PLAW-108publ176-s227.xml", "49")
    by_target = {str(op.target): op for op in report.operations()}
    conditioned = by_target["title:49/section:44702/subsection:a"]
    assert conditioned.source is not None
    assert conditioned.source.legal_status is PENDING_CONDITION_STATUS
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID in conditioned.provenance_tags
    finding = report.instructions[0].finding
    assert finding is not None
    assert finding.rule_id == UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID
    assert "last day of the 7-year period" in finding.message
    for target in (
        "title:49/section:44709/subsection:a",
        "title:49/section:44711/subsection:a/paragraph:7",
    ):
        op = by_target[target]
        assert op.source is not None
        assert op.source.legal_status is COMMENCED_STATUS
        assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID not in op.provenance_tags


def test_real_pl109_163_s611_post_termination_commencement_stays_pending() -> None:
    # Exact USLM excerpt of PL 109-163 §611: "Effective immediately after the
    # termination, pursuant to subsection (b) of section 1022 of Public Law
    # 109-13 ..., of the amendments made by subsection (a) of such section 1022,
    # section 403(l) of title 37 ... is amended by striking "180 days" each place
    # it appears and inserting "365 days"."
    report = _lower_fixture("PLAW-109publ163-s611.xml", "37")
    (op,) = report.operations()
    assert str(op.target) == "title:37/section:403"
    assert op.source is not None
    assert op.source.legal_status is PENDING_CONDITION_STATUS
    assert UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID in op.provenance_tags
    (instruction,) = report.instructions
    assert instruction.finding is not None
    assert instruction.finding.rule_id == UNRECOGNIZED_EFFECTIVE_CONDITION_RULE_ID
    assert "immediately after the termination" in instruction.finding.message
