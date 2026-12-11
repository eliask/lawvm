"""Console controls for the maintained checked Finnish batch route.

The archive cases skip without local Finlex and its current amendment index.
The console uses its ordinary dispatch; checked cases use the real replay producer.
"""

import json
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from functools import wraps
from hashlib import sha256
from pathlib import Path

import pytest

from lawvm import corpus_store, provision_state, provision_state_response, runtime_frame_reserve
from lawvm.core import selected_legal_state_cut as core
from lawvm.core.ir import LegalAddress
from lawvm.finland import amendment_index, checked_reconcile_batch as batch_read
from lawvm.finland import checked_permanent_section_read as section_read
from lawvm.finland import replay_entrypoint as replay
from lawvm.finland import replay_pipeline
from lawvm.finland.enactment_genesis import whole_work_original_consumption as original
from lawvm.finland.replay_request import ReplayXmlRequest, ReplayXmlSinks, dated_whole_work_replay_request
from lawvm.finland.statute import ReplayResult
from lawvm.finland.transparent_store import TransparentCorpusStore
from lawvm.tools import reconcile

_WORK = "2023/127"
_DATES = ("2023-02-01", "2023-02-02")
_SELECTORS = ("section:3", "section:4")


def _metadata(path: Path) -> tuple[int, int, int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@pytest.fixture
def frozen_finlex(monkeypatch: pytest.MonkeyPatch):
    src = Path(__file__).resolve().parents[1] / "src"
    for module in (corpus_store, provision_state, provision_state_response, runtime_frame_reserve,
                   amendment_index, core, section_read, replay, original, batch_read, reconcile):
        assert Path(module.__file__).resolve().is_relative_to(src)
    monkeypatch.setenv("LAWVM_TRANSPARENT_CACHE_ONLY", "1")
    path, _ = corpus_store.resolve_farchive_path("finlex.farchive")
    if not path.is_file() or path.stat().st_size < 65536:
        pytest.skip("requires a populated local Finlex archive")
    index = amendment_index._default_cache_csv()
    with closing(corpus_store.get_corpus_store(readonly=True)) as corpus:
        if not amendment_index._amendment_index_cache_is_current(
            index, amendment_index._corpus_source_fingerprint(corpus),
        ):
            pytest.skip("requires a current local Finlex amendment index")
    metadata = _metadata(path), _metadata(index)
    open_archive = corpus_store.open_corpus_archive

    @wraps(open_archive)
    def open_readonly(name: str, *, allow_create: bool = False, writable: bool = False,
                      explicit_env: str = "LAWVM_FARCHIVE_DB"):
        assert not allow_create and not writable
        opened = open_archive(name, allow_create=allow_create, writable=writable, explicit_env=explicit_env)
        assert opened[1].resolve() == path.resolve()
        return opened

    monkeypatch.setattr(corpus_store, "open_corpus_archive", open_readonly)
    yield
    assert (_metadata(path), _metadata(index)) == metadata


def _observe_replays(
    monkeypatch: pytest.MonkeyPatch, *,
    alter_request: Callable[[ReplayXmlRequest], ReplayXmlRequest] | None = None,
    alter_result: Callable[[ReplayResult], ReplayResult] | None = None,
) -> list[ReplayXmlRequest]:
    replay_xml = replay.replay_xml
    requests: list[ReplayXmlRequest] = []

    @wraps(replay_xml)
    def run(*, request: ReplayXmlRequest, sinks: ReplayXmlSinks | None = None) -> ReplayResult:
        requests.append(request)
        result = replay_xml(request=alter_request(request) if alter_request else request, sinks=sinks)
        return alter_result(result) if alter_result else result

    monkeypatch.setattr(replay, "replay_xml", run)
    return requests


def _poison_compatibility(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args, **kwargs):
        pytest.fail("checked reconcile batch called compatibility provision-state")

    for name in ("resolve_provision_state", "compile_provision_state_runtime", "_compile_provision_state_runtime"):
        monkeypatch.setattr(provision_state, name, forbidden)


def _expect_no_rows(monkeypatch: pytest.MonkeyPatch, capsys, diagnostic: str):
    def no_core(*args, **kwargs):
        pytest.fail("reconcile called Core for a refused batch")

    def no_render(*args, **kwargs):
        pytest.fail("reconcile rendered a provision from a refused batch")

    monkeypatch.setattr(batch_read, "_account_checked_permanent_cut", no_core)
    monkeypatch.setattr(batch_read, "_verify_checked_permanent_section_account", no_core)
    monkeypatch.setattr(provision_state_response, "_render_checked_permanent_section", no_render)
    with pytest.raises(SystemExit) as failure:
        _run_cli(monkeypatch, date=_DATES[0])
    assert failure.value.code == 1
    refusal = failure.value.__context__
    assert isinstance(refusal, batch_read.CheckedReconcileBatchUnavailable)
    assert str(refusal) == diagnostic
    visible = capsys.readouterr()
    assert visible.out == ""
    assert f"ERROR: {diagnostic}" in visible.err.splitlines()
    print(diagnostic, "exit 1, empty stdout, no Core or render calls")


def _run_cli(monkeypatch: pytest.MonkeyPatch, *, date: str, work: str = _WORK,
             selectors: tuple[str, ...] = _SELECTORS, query_type: str = "governing",
             at_amendment: str | None = None) -> None:
    primary, *also = selectors
    args = ["lawvm", "reconcile", work, primary, "--as-of", date, "--query-type", query_type, "--json"]
    for selector in also:
        args.extend(("--also", selector))
    if at_amendment is not None:
        args.extend(("--at-amendment", at_amendment))
    monkeypatch.setattr("sys.argv", args)
    runtime_frame_reserve.cli_main()


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize(("date", "selectors", "labels"), [
    (_DATES[0], _SELECTORS, ["3", "4"]),
    (_DATES[1], _SELECTORS, ["3", "4"]),
    (_DATES[1], _SELECTORS[::-1], ["4", "3"]),
], ids=["feb-01", "feb-02", "reverse-order"])
def test_checked_batch_from_one_dated_attempt(monkeypatch, capsys, date, selectors, labels):
    calls = _observe_replays(monkeypatch)
    _poison_compatibility(monkeypatch)
    admitted_uses: list[tuple[str, str]] = []
    verified = []
    rendered = []
    match_use = replay_pipeline._matches_reviewed_primary_amendment_use
    verify = batch_read._verify_checked_permanent_section_account
    render = provision_state_response._render_checked_permanent_section

    @wraps(match_use)
    def observe_use(plan, amendment_id, slot, handoff):
        accepted = match_use(plan, amendment_id, slot, handoff)
        if accepted:
            admitted_uses.append((amendment_id, plan.parent_id))
        return accepted

    @wraps(verify)
    def observe_verification(*args, **kwargs):
        member = verify(*args, **kwargs)
        verified.append((kwargs["address"], member))
        return member

    @wraps(render)
    def observe_render(**kwargs):
        rendered.append((kwargs["address"], kwargs["account"], kwargs["selection"]))
        return render(**kwargs)

    monkeypatch.setattr(replay_pipeline, "_matches_reviewed_primary_amendment_use", observe_use)
    monkeypatch.setattr(batch_read, "_verify_checked_permanent_section_account", observe_verification)
    monkeypatch.setattr(provision_state_response, "_render_checked_permanent_section", observe_render)
    _run_cli(monkeypatch, date=date, selectors=selectors)
    visible = capsys.readouterr()
    batch = json.loads(visible.out)["reconcile_batch"]
    rows = batch["results"]
    assert (batch["statute_id"], batch["as_of"], batch["query_type"]) == (_WORK, date, "governing")
    assert [(row["selector"], row["locator"]) for row in rows] == [(s, s) for s in selectors]
    assert [row["replay"]["replay_status"] for row in rows] == ["selected", "selected"]
    assert [row["replay"]["version"]["effective"] for row in rows] == ["2023-01-31"] * 2
    assert [row["replay"]["text"].split(maxsplit=1)[0] for row in rows] == labels
    (request,) = calls
    assert (request.parent_id, request.mode, request.as_of) == (_WORK, "legal_pit", date)
    assert not request._ordinary_cli_bound_amendment_policy and request._ordinary_dated_section_read is None
    assert request._dated_whole_work_amendment_policy
    assert admitted_uses == [("2026/87", _WORK)]
    assert [address for address, _ in verified] == [LegalAddress(path=(("section", label),)) for label in labels]
    for (address, proof), (rendered_address, account, selection) in zip(verified, rendered, strict=True):
        assert rendered_address == address and account is proof.account and selection is proof.selection
    print(date, len(calls), [(row["selector"], row["verdict"], row["agree_ratio"]) for row in rows],
          len(visible.out.encode()), sha256(visible.out.encode()).hexdigest())


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("replacement", ["section:8", None], ids=["substitution", "omission"])
def test_checked_batch_refuses_changed_producer_population(monkeypatch, capsys, replacement):
    def alter(request: ReplayXmlRequest) -> ReplayXmlRequest:
        binding = request._reconcile_batch_read
        assert binding is not None
        first, second = binding.selectors
        offered = (first,) if replacement is None else (
            first, replace(second, selector=replacement, address=LegalAddress(path=(("section", "8"),))),
        )
        return replace(request, _reconcile_batch_read=replace(binding, selectors=offered))

    calls = _observe_replays(monkeypatch, alter_request=alter)
    _poison_compatibility(monkeypatch)
    _expect_no_rows(monkeypatch, capsys, "reconcile_batch_selector_population")
    assert len(calls) == 1


def _completed_batch_donor() -> ReplayResult:
    date = _DATES[0]
    with closing(corpus_store.get_corpus_store(readonly=True)) as corpus:
        binding = batch_read._bind_reconcile_batch(work_id=_WORK, as_of=date, selectors=_SELECTORS,
                                                   original=corpus.read_source(_WORK))
    request = replace(dated_whole_work_replay_request(parent_id=_WORK, as_of=date), _reconcile_batch_read=binding)
    donor = replay._attempt_checked_dated_replay(request=request)
    assert donor is not None
    return donor


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("receipt_only", [False, True], ids=["entire-attempt", "receipt-only"])
def test_checked_batch_refuses_equal_root_foreign_attempt(monkeypatch, capsys, receipt_only):
    donor = _completed_batch_donor()
    def substitute(result: ReplayResult) -> ReplayResult:
        current, foreign = (value.products._checked_dated_cut_custody for value in (result, donor))
        assert current is not None and foreign is not None and current is not foreign
        assert current.outcome.cut.cut_root == foreign.outcome.cut.cut_root
        assert current.outcome.value.value_root == foreign.outcome.value.value_root
        receipt = donor._reconcile_batch_receipt
        assert receipt is not None and receipt.run_account is donor.run_account
        return replace(result, _reconcile_batch_receipt=receipt) if receipt_only else donor

    calls = _observe_replays(monkeypatch, alter_result=substitute)
    _poison_compatibility(monkeypatch)
    diagnostic = "reconcile_batch_receipt_detached" if receipt_only else "reconcile_batch_foreign_attempt"
    _expect_no_rows(monkeypatch, capsys, diagnostic)
    assert len(calls) == 1


@pytest.mark.usefixtures("frozen_finlex")
def test_checked_batch_refuses_mixed_attempt_custody(monkeypatch, capsys):
    donor = _completed_batch_donor()

    def cross(result: ReplayResult) -> ReplayResult:
        current = result.products._checked_dated_cut_custody
        foreign = donor.products._checked_dated_cut_custody
        assert current is not None and foreign is not None and current is not foreign
        assert current.outcome is not foreign.outcome and current.request is not foreign.request
        assert current.outcome.cut.cut_root == foreign.outcome.cut.cut_root
        assert current.outcome.value.value_root == foreign.outcome.value.value_root
        receipt = result._reconcile_batch_receipt
        assert receipt is not None and receipt.run_account is result.run_account
        assert receipt.read is calls[0]._reconcile_batch_read and receipt.cut_custody is current
        assert result.run_account is not donor.run_account
        assert result.ctx is not donor.ctx
        # Keep the live receipt/account/source reads together. Deliver the
        # donor's intact context and cut package alongside that genuine receipt.
        return replace(
            donor,
            _reconcile_batch_receipt=receipt,
            run_account=result.run_account,
            source_read_results=result.source_read_results,
        )

    calls = _observe_replays(monkeypatch, alter_result=cross)
    _poison_compatibility(monkeypatch)
    _expect_no_rows(monkeypatch, capsys, "reconcile_batch_cut_custody_mismatch")
    assert len(calls) == 1


@pytest.mark.usefixtures("frozen_finlex")
@pytest.mark.parametrize("remove_receipt", [False, True], ids=["account-copy", "missing-receipt"])
def test_checked_batch_refuses_detached_receipt(monkeypatch, capsys, remove_receipt):
    def detach(result: ReplayResult) -> ReplayResult:
        assert result.run_account is not None
        if remove_receipt:
            return replace(result, _reconcile_batch_receipt=None)
        # All cut, binding and source-read objects survive. Detach just the
        # account the genuine producer receipt names from the delivered attempt.
        return replace(result, run_account=replace(result.run_account))

    calls = _observe_replays(monkeypatch, alter_result=detach)
    _poison_compatibility(monkeypatch)
    _expect_no_rows(monkeypatch, capsys, "reconcile_batch_receipt_detached")
    assert len(calls) == 1


@pytest.mark.usefixtures("frozen_finlex")
def test_selected_batch_refuses_changed_original(monkeypatch, capsys):
    read_source = TransparentCorpusStore.read_source

    @wraps(read_source)
    def changed_original(self, sid):
        payload = read_source(self, sid)
        if sid == _WORK:
            assert payload is not None
            return payload + b"\n"
        return payload

    monkeypatch.setattr(TransparentCorpusStore, "read_source", changed_original)
    calls = _observe_replays(monkeypatch)
    _poison_compatibility(monkeypatch)
    _expect_no_rows(monkeypatch, capsys, f"reconcile_batch_original_revision: {_WORK}")
    assert calls == []


@pytest.mark.usefixtures("frozen_finlex")
def test_unplaced_selector_cannot_start_batch_replay(monkeypatch):
    calls = _observe_replays(monkeypatch)
    # Unqualified requests cannot enter this reader via ordinary dispatch.
    with pytest.raises(batch_read.CheckedReconcileBatchUnavailable, match=r"reconcile_batch_selector_original_placement: section:99"):
        batch_read._read_checked_reconcile_batch(work_id=_WORK, as_of=_DATES[0], selectors=("section:3", "section:99"))
    assert calls == []


@pytest.mark.parametrize(("work", "date", "selectors", "query_type", "at_amendment"), [
    (_WORK, _DATES[0], _SELECTORS[::-1], "governing", None),
    (_WORK, "2023-02-03", _SELECTORS, "governing", None),
    ("2024/716", _DATES[0], _SELECTORS, "governing", None),
    (_WORK, _DATES[0], ("section:3", "section:4/subsection:1"), "governing", None),
    (_WORK, _DATES[0], ("section:3", "section:3"), "governing", None),
    (_WORK, _DATES[0], (*_SELECTORS, "section:5"), "governing", None),
    (_WORK, _DATES[0], _SELECTORS, "in_force", None),
    (_WORK, _DATES[0], _SELECTORS, "governing", "2026/87"),
    (_WORK, _DATES[0], _SELECTORS, "governing", ""),
], ids=["reverse-feb-01", "other-date", "other-work", "deep", "repeated", "surplus",
        "in-force", "amendment-targeted", "explicit-empty-amendment"])
def test_unqualified_requests_reach_compatibility(monkeypatch, capsys, work, date, selectors, query_type, at_amendment):
    def checked(*args, **kwargs):
        pytest.fail("unqualified batch reached the checked reader")

    def compatibility(**kwargs):
        assert kwargs == dict(statute_id=work, selectors=selectors, as_of=date, query_type=query_type,
                              jurisdiction="fi", at_amendment=at_amendment or "")
        return ()

    monkeypatch.setattr(reconcile, "_reconcile_checked_provisions", checked)
    monkeypatch.setattr(reconcile, "reconcile_provisions", compatibility)
    _run_cli(monkeypatch, work=work, date=date, selectors=selectors, query_type=query_type, at_amendment=at_amendment)
    assert json.loads(capsys.readouterr().out)["reconcile_batch"]["results"] == []


@pytest.mark.usefixtures("frozen_finlex")
def test_in_force_control_uses_existing_route(monkeypatch, capsys):
    calls = _observe_replays(monkeypatch)
    _run_cli(monkeypatch, work="2021/186", date="2021-04-15", selectors=("section:1", "section:2"),
             query_type="in_force")
    visible = capsys.readouterr()
    rows = json.loads(visible.out)["reconcile_batch"]["results"]
    assert [(row["selector"], row["replay"]["replay_status"]) for row in rows] == [
        ("section:1", "selected"), ("section:2", "timeline_unverified"),
    ]
    (request,) = calls
    assert request.mode == "official_consolidation" and not request.as_of
    assert not request._ordinary_cli_bound_amendment_policy
    print("2021/186", len(calls), request.mode, len(visible.out.encode()), sha256(visible.out.encode()).hexdigest())
