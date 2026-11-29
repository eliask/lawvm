"""The Norway amendment index is a JSON artifact that keeps parser adjudications.

A parser adjudication recorded while indexing must survive save and load: its
detail crosses the file as a JSON projection.
"""

import io
import tarfile

from lawvm.norway.index import build_no_amendment_index, load_no_amendment_index, save_no_amendment_index

# "§ 5 skal lyde:" with no act to route it to: a blocking base-unresolved residual.
_UNROUTED_LEAD_XML = (
    '<?xml version="1.0" encoding="utf-8"?><html lang="nb"><body><main>'
    '<section data-name="kapI"><article class="defaultP">§ 5 skal lyde:</article></section>'
    "</main></body></html>"
).encode()


def test_index_with_parser_adjudication_round_trips(tmp_path) -> None:
    archive_path = tmp_path / "lovtidend-avd1-2001-2025.tar.bz2"
    with tarfile.open(archive_path, "w:bz2") as tf:
        info = tarfile.TarInfo("lti/2025/nl-20250202-005.xml")
        info.size = len(_UNROUTED_LEAD_XML)
        tf.addfile(info, io.BytesIO(_UNROUTED_LEAD_XML))
    index = build_no_amendment_index(tmp_path)
    index_path = tmp_path / "no_index.json"

    save_no_amendment_index(index, index_path)
    loaded = load_no_amendment_index(index_path)

    [diagnostic] = [row for row in loaded.diagnostics if row.get("kind") == "no_parse_unstructured_lead_base_unresolved"]
    assert diagnostic["blocking"] is True
    assert diagnostic["detail"]["rule_id"] == "no_parse_unstructured_lead_base_unresolved"
    assert diagnostic["detail"]["source_excerpt"] == "§ 5 skal lyde:"
    assert diagnostic["detail"]["lead_index"] == 0
