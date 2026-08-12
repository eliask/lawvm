"""Production-path witnesses for the audit staleness input-failure ledger."""

from argparse import Namespace

from lawvm.tools import audit


class _FakeCorpusStore:
    def list_statute_ids(self) -> list[str]:
        return ["1990/1", "1990/2"]

    def oracle_path_index(self) -> list[str]:
        return ["1990/1", "1990/2"]

    def read_source(self, statute_id: str) -> bytes:
        if statute_id == "1990/2":
            raise RuntimeError("source unavailable")
        return b"<root/>"

    def read_oracle(self, statute_id: str) -> bytes:
        if statute_id == "1990/2":
            raise RuntimeError("oracle unavailable")
        return b"<root/>"


def test_staleness_cli_retains_source_and_oracle_failures(monkeypatch, tmp_path, capsys) -> None:
    graph_dir = tmp_path / "graph"
    graph_dir.mkdir()
    (graph_dir / "amendments.json").write_text(
        '{"1990/1": ["2021/1"], "1990/2": ["2021/2"]}\n',
        encoding="utf-8",
    )
    output = tmp_path / "staleness.csv"
    monkeypatch.setattr(audit, "_make_corpus_store", lambda: _FakeCorpusStore())

    audit.cmd_staleness(
        Namespace(
            graph=str(graph_dir),
            output=str(output),
            top=10,
            min_year=2020,
        )
    )

    captured = capsys.readouterr()
    assert "Input failures retained: 2" in captured.err
    assert '"stage": "source_read"' in captured.err
    assert '"stage": "oracle_read"' in captured.err
    assert output.exists()


def test_staleness_failure_witness_is_bounded_and_typed() -> None:
    failure = audit.StalenessScanFailure("s" * 500, "t" * 200, "d" * 500)

    assert failure.rule_id == "lawvm_audit_staleness_input_failed"
    assert len(failure.statute_id) == 200
    assert len(failure.stage) == 120
    assert len(failure.detail) == 400
    assert failure.to_dict()["detail"] == failure.detail
