"""The Finnish local dated reader's pre-attempt eligibility gate.

The local dated reader may start a whole-work replay only when the work's
archived original scope receives. These tests drive that gate through the
local service (the production consumer), count replay starts at the replay
entry point, and keep the reviewed work and the incumbent seam values as
controls.

The corpus-backed tests need the canonical read-only archive. When the archive
or a named work is absent they skip; a skip is not corpus qualification.
"""

import hashlib
import json
from collections.abc import Mapping
from contextlib import closing

import pytest

from lawvm.api.domain import StateQuery, StateResult, to_jsonable
from lawvm.api.service import LocalService, LocalServiceConfig, WorkNotFoundError
from lawvm.corpus_store import CorpusArchiveMissingError, get_corpus_store
from lawvm.finland import dated_read_eligibility, replay_entrypoint
from lawvm.finland.dated_read_eligibility import (
    ELIGIBLE_RULE_ID,
    ORIGINAL_SCOPE_WITHHELD_RULE_ID,
    SOURCE_UNAVAILABLE_RULE_ID,
    CheckedDatedReadEligibility,
    CheckedDatedReadEligibilityDecision,
    checked_dated_read_eligibility,
)
from lawvm.finland.enactment_genesis.whole_work_original_consumption import (
    WholeWorkOriginalConsumptionStatus,
    WholeWorkOriginalWithholdReason,
)
from lawvm.finland.replay_entrypoint import supports_checked_dated_whole_work
from lawvm.finland.replay_request import ReplayXmlRequest
from lawvm.provision_state import resolve_provision_state


@pytest.fixture
def replay_starts(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Record every dated whole-work attempt the reader starts."""
    starts: list[object] = []
    original = replay_entrypoint._attempt_checked_dated_replay

    def counted(*, request: ReplayXmlRequest) -> object:
        starts.append(request)
        return original(request=request)

    monkeypatch.setattr(replay_entrypoint, "_attempt_checked_dated_replay", counted)
    return starts


def _corpus_has(work_id: str) -> bool:
    try:
        with closing(get_corpus_store(readonly=True)) as corpus:
            return corpus.read_source(work_id) is not None
    except CorpusArchiveMissingError as exc:
        pytest.skip(f"canonical archive unavailable: {exc}")
        return False


def _state(service: LocalService, *, statute_id: str, provision: str, as_of: str) -> StateResult:
    try:
        return service.state(StateQuery(statute_id=statute_id, provision=provision, as_of=as_of))
    except WorkNotFoundError as exc:
        pytest.skip(f"corpus lacks {statute_id}: {exc}")


def _text_block(result: StateResult) -> Mapping[str, object]:
    """The served text block of one state payload."""
    text = result.payload["text"]
    assert isinstance(text, Mapping), "state payload must carry a text block"
    return text


def _served_text(result: StateResult) -> str:
    """The rendered text of one served state payload."""
    rendered = _text_block(result)["rendered"]
    assert isinstance(rendered, str), "state payload text must be a rendered string"
    return rendered


def test_eligible_work_serves_the_incumbent_section_text(replay_starts: list[object]) -> None:
    if not _corpus_has("2024/482"):
        pytest.skip("corpus lacks 2024/482")
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="2024/482", provision="section:4", as_of="2024-07-22")
    assert result.status == "selected"
    assert len(replay_starts) == 1

    text = _served_text(result)
    incumbent = resolve_provision_state(
        statute_id="2024/482",
        provision="section:4",
        as_of="2024-07-22",
    )
    assert incumbent["provision_status"] == "selected"
    assert text == incumbent["text"]["rendered"]
    assert len(text) == 1799
    assert hashlib.sha256(text.encode()).hexdigest().startswith("facef5a56e4e")

    wire = json.dumps(to_jsonable(dict(result.payload)), sort_keys=True)
    assert "DATED_READ" not in wire


def test_preceding_day_is_unavailable_and_not_absence(replay_starts: list[object]) -> None:
    if not _corpus_has("2024/482"):
        pytest.skip("corpus lacks 2024/482")
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="2024/482", provision="section:4", as_of="2024-07-21")
    assert result.status == "unavailable"
    assert len(replay_starts) == 1
    assert _text_block(result)["available"] is False
    assert _served_text(result) == ""

    incumbent = resolve_provision_state(
        statute_id="2024/482",
        provision="section:4",
        as_of="2024-07-21",
    )
    assert incumbent["provision_status"] == "absent"


def test_reviewed_work_keeps_its_route_and_needs_no_eligibility(
    replay_starts: list[object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not _corpus_has("2023/127"):
        pytest.skip("corpus lacks 2023/127")

    def forbidden(**_: object) -> object:
        raise AssertionError("the reviewed work must not consult the new eligibility gate")

    monkeypatch.setattr(dated_read_eligibility, "checked_dated_read_eligibility", forbidden)
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="2023/127", provision="section:1", as_of="2024-07-22")
    assert result.status == "selected"
    assert len(replay_starts) == 1
    assert len(_served_text(result)) == 890
    assert hashlib.sha256(_served_text(result).encode()).hexdigest().startswith("d7aef828ee7b")
    assert supports_checked_dated_whole_work("2023/127") is True
    assert supports_checked_dated_whole_work("2024/482") is False


def test_scope_withheld_work_starts_no_replay(replay_starts: list[object]) -> None:
    if not _corpus_has("2023/9"):
        pytest.skip("corpus lacks 2023/9")
    service = LocalService(LocalServiceConfig())
    result = _state(service, statute_id="9/2023", provision="section:1", as_of="2024-01-01")
    assert result.status == "unavailable"
    assert _served_text(result) == ""
    assert replay_starts == []

    with closing(get_corpus_store(readonly=True)) as corpus:
        record = checked_dated_read_eligibility(work_id="2023/9", as_of="2024-01-01", corpus=corpus)
    assert record.decision is CheckedDatedReadEligibilityDecision.WITHHELD
    assert record.rule_id == ORIGINAL_SCOPE_WITHHELD_RULE_ID
    assert record.original_scope_status is WholeWorkOriginalConsumptionStatus.WITHHELD
    assert record.withhold_reason is WholeWorkOriginalWithholdReason.SOURCE_PLACEMENT_UNRESOLVED
    assert record.section_count == 0


class _MissingSource:
    def read_source(self, work_id: str) -> bytes | None:
        return None


class _SyntheticSource:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read_source(self, work_id: str) -> bytes | None:
        return self._payload


def test_missing_source_is_withheld_without_scope_facts() -> None:
    record = checked_dated_read_eligibility(
        work_id="2099/1",
        as_of="2024-01-01",
        corpus=_MissingSource(),
    )
    assert record.decision is CheckedDatedReadEligibilityDecision.WITHHELD
    assert record.rule_id == SOURCE_UNAVAILABLE_RULE_ID
    assert record.source_digest is None
    assert record.original_scope_status is None
    assert record.withhold_reason is None
    assert record.section_count is None


def test_sub_numbered_archive_key_is_an_exact_key() -> None:
    record = checked_dated_read_eligibility(
        work_id="1734/1-000",
        as_of="2024-01-01",
        corpus=_MissingSource(),
    )
    assert record.work_id == "1734/1-000"
    assert record.rule_id == SOURCE_UNAVAILABLE_RULE_ID


@pytest.mark.parametrize("work_id", ["2023/%", "2023/9_1", "2023", "2023/"])
def test_pattern_and_malformed_keys_are_refused(work_id: str) -> None:
    with pytest.raises(ValueError):
        checked_dated_read_eligibility(
            work_id=work_id,
            as_of="2024-01-01",
            corpus=_MissingSource(),
        )


def test_synthetic_original_without_sections_is_withheld() -> None:
    payload = (
        b'<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">'
        b'<act contains="originalVersion" name="main"><meta/><body/></act>'
        b"</akomaNtoso>"
    )
    record = checked_dated_read_eligibility(
        work_id="2099/2",
        as_of="2024-01-01",
        corpus=_SyntheticSource(payload),
    )
    assert record.decision is CheckedDatedReadEligibilityDecision.WITHHELD
    assert record.rule_id == ORIGINAL_SCOPE_WITHHELD_RULE_ID
    assert record.withhold_reason is WholeWorkOriginalWithholdReason.NO_ORIGINAL_SECTIONS


def test_eligibility_carrier_rejects_a_rule_that_contradicts_its_decision() -> None:
    with pytest.raises(ValueError):
        CheckedDatedReadEligibility(
            work_id="2024/482",
            as_of="2024-07-22",
            decision=CheckedDatedReadEligibilityDecision.ELIGIBLE,
            rule_id=SOURCE_UNAVAILABLE_RULE_ID,
            source_digest=None,
            section_count=None,
            original_scope_status=None,
            withhold_reason=None,
        )


def test_eligible_receipt_requires_a_consumed_scope() -> None:
    with pytest.raises(ValueError):
        CheckedDatedReadEligibility(
            work_id="2024/482",
            as_of="2024-07-22",
            decision=CheckedDatedReadEligibilityDecision.ELIGIBLE,
            rule_id=ELIGIBLE_RULE_ID,
            source_digest="0" * 64,
            section_count=0,
            original_scope_status=WholeWorkOriginalConsumptionStatus.WITHHELD,
            withhold_reason=None,
        )
