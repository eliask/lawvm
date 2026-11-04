"""Snapshot packers retire every opened layer on setup or write failure."""

import pytest

from lawvm.substrate import eu_ingest, locus
from lawvm.substrate.exporter import _LayerWriter
from tests.substrate.test_eu_ingest import _synthetic_nodes
from tests.substrate.test_locus import _synthetic_rows


@pytest.mark.parametrize("producer", ["locus", "eu"])
@pytest.mark.parametrize("failure", ["open", "write"])
def test_snapshot_writer_failure_closes_open_handles(tmp_path, monkeypatch, producer, failure):
    opened = []
    original_init = _LayerWriter.__init__
    original_write = _LayerWriter.write
    attempts = 0

    def init(self, *args, **kwargs):
        nonlocal attempts
        if failure == "open":
            attempts += 1
            if attempts == 3:
                raise OSError("layer setup failed")
        original_init(self, *args, **kwargs)
        opened.append(self)

    def write(self, body):
        nonlocal attempts
        if failure == "write":
            attempts += 1
            if attempts == 4:
                raise OSError("layer write failed")
        return original_write(self, body)

    monkeypatch.setattr(_LayerWriter, "__init__", init)
    monkeypatch.setattr(_LayerWriter, "write", write)
    with pytest.raises(OSError, match=f"layer {failure if failure == 'write' else 'setup'} failed") as error:
        if producer == "locus":
            key = locus.WorkKey(state="zz", city="testville", county=None, jurisdiction_type="cities")
            locus.export_snapshot_pack("", key, tmp_path / "pack", rows=_synthetic_rows(), quiet=True)
        else:
            eu_ingest.export_eu_regulation_pack(
                "unused", celex="32016R0679", out_dir=tmp_path / "pack",
                nodes=_synthetic_nodes(), quiet=True,
            )
    assert error.value is not None  # Keep the traceback alive while checking handles.
    assert len(opened) >= 2
    assert all(writer._fh.closed for writer in opened)
