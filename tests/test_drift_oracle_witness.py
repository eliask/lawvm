"""Production oracle-comparison paths retain content-addressed evidence."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lawvm.corpus_store import CorpusStore
from lawvm.core.source_witness import DigestWitness, SourceWitness
from lawvm.tools.drift import SectionResult, _analyse_statute, _write_csv

_AKN_NS = "http://docs.oasis-open.org/legaldocml/ns/akn/3.0"


def _xml(text: str) -> bytes:
    return (
        f'<akomaNtoso xmlns="{_AKN_NS}"><body>'
        f"<section><num>1 §</num><content><p>{text}</p></content></section>"
        "</body></akomaNtoso>"
    ).encode("utf-8")


class _MemoryStore(CorpusStore):
    def __init__(self, source: bytes, oracle: bytes) -> None:
        self._source = source
        self._oracle = oracle

    def read_source(self, sid: str) -> bytes | None:
        return self._source if sid == "2020/1" else None

    def read_oracle(self, sid: str) -> bytes | None:
        return self._oracle if sid == "2020/1" else None

    def read_media(self, sid: str, filename: str) -> bytes | None:
        return None

    def read_corrigendum_media(self, sid: str, filename: str) -> bytes | None:
        return None

    def read_attachment_media(self, sid: str, filename: str) -> bytes | None:
        return None

    def list_statute_ids(self) -> list[str]:
        return ["2020/1"]

    def oracle_path_index(self, **kwargs: object) -> dict[str, str]:
        return {"2020/1": "memory://2020/1/oracle"}

    def read_locator(self, locator: str) -> bytes | None:
        return None


class _WitnessOnlyOracleStore(_MemoryStore):
    def __init__(self, source: bytes, oracle: bytes) -> None:
        super().__init__(source, oracle)
        self.witness_calls = 0

    def read_oracle(self, sid: str) -> bytes | None:
        raise AssertionError("drift must not bypass the oracle witness waist")

    def read_oracle_witness(
        self, sid: str
    ) -> tuple[bytes, SourceWitness] | None:
        self.witness_calls += 1
        if sid != "2020/1":
            return None
        return self._oracle, SourceWitness(
            source_role="consolidated_oracle_xml",
            artifact_id=sid,
            digest=DigestWitness(
                digest_algorithm="sha256",
                digest=hashlib.sha256(self._oracle).hexdigest(),
            ),
        )


def test_corpus_store_default_oracle_witness_is_content_addressed() -> None:
    oracle = b"oracle bytes"
    store = _MemoryStore(b"source bytes", oracle)

    witnessed = store.read_oracle_witness("2020/1")

    assert witnessed is not None
    data, witness = witnessed
    assert data == oracle
    assert witness.source_role == "consolidated_oracle_xml"
    assert witness.artifact_id == "2020/1"
    assert witness.digest is not None
    assert witness.digest.digest == hashlib.sha256(oracle).hexdigest()
    assert store.read_oracle_witness("missing") is None


def test_drift_production_path_consumes_and_projects_oracle_witness(
    tmp_path: Path,
) -> None:
    source = _xml("base text")
    oracle = _xml("oracle text")
    store = _WitnessOnlyOracleStore(source, oracle)

    results = _analyse_statute("2020/1", set(), store)

    assert store.witness_calls == 1
    assert len(results) == 1
    result = results[0]
    assert result.oracle_witness.source_role == "consolidated_oracle_xml"
    expected_digest = f"sha256:{hashlib.sha256(oracle).hexdigest()}"
    assert result.oracle_digest == expected_digest

    output = tmp_path / "drift.csv"
    _write_csv(results, output)
    csv_text = output.read_text(encoding="utf-8")
    assert "oracle_digest" in csv_text.splitlines()[0]
    assert expected_digest in csv_text


def test_section_result_rejects_oracle_witness_without_digest() -> None:
    with pytest.raises(ValueError, match="DRIFT_ORACLE_WITNESS_DIGEST_REQUIRED"):
        SectionResult(
            sid="2020/1",
            label="1",
            base_text="base",
            oracle_text="oracle",
            similarity=0.5,
            touched=False,
            oracle_witness=SourceWitness(source_role="consolidated_oracle_xml"),
        )
