from __future__ import annotations

from types import SimpleNamespace

from lawvm.tools import bilingual


def test_compare_statute_retains_bounded_failure_projection() -> None:
    class _Reader:
        def read_lang(self, sid: str, lang: str) -> bytes:
            raise RuntimeError("read failed " + ("x" * 500))

    result = bilingual.compare_statute("2020/1", _Reader())

    assert result.error is not None
    assert result.error.startswith("compare_statute: RuntimeError: read failed ")
    assert len(result.error) == 400 + len("compare_statute: ")


def test_reader_close_retains_typed_failure() -> None:
    class _Archive:
        def close(self) -> None:
            raise OSError("close failed")

    reader = object.__new__(bilingual._FarchiveBilingualReader)
    reader._cs = SimpleNamespace(_archive=_Archive())
    reader.close_failure = None

    reader.close()

    assert reader.close_failure is not None
    assert reader.close_failure.stage == "archive_close"
    assert reader.close_failure.to_dict()["rule_id"] == "fi_bilingual_failure"
