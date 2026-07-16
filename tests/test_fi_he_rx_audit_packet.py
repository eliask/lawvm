"The RX blind-audit PACKET GENERATOR — structural + blindness gate (task #22b, lawvm side).\n\nThis test asserts the\nproducer's contract WITHOUT the compiler:\n\n  * COMPLETENESS — exactly the 44 frozen reliance-grade RX cells generate a packet (the compiler's\n    census-completeness gate demands exact set equality; a 43-of-44 is a failure).\n  * BLINDNESS (structural) — no StageA packet leaks a candidate op / XML reference / RX status /\n    census term / real claim id (he-id). The real claim id lives ONLY in the sealed unit map.\n  * UNIT-MAP ROUND-TRIP — the opaque audit_id <-> real claim id mapping round-trips and is the ONLY\n    place it exists; the presentation order is a salted permutation of the handles.\n  * CONTENT-ADDRESSING — the packet root re-derives from the rendered locus material, and each\n    rendered image's stored sha256 matches its PNG bytes (an INDEPENDENT poppler renderer).\n  * STAGE-B SHAPE — every candidate envelope carries exactly the six neutral MATERIAL_FIELDS.\n\nSkipped cleanly when the farchive is absent (fresh-clone CI stays green); marked slow.\n"
from __future__ import annotations

import json
from pathlib import Path

import pytest

from lawvm.finland import he_seqA_slice as slice_mod
from lawvm.tools import fi_he_rx_audit_packet as pkt

_FARCHIVE = Path(slice_mod.FARCHIVE_REL)
_SKIP = not _FARCHIVE.exists()
pytestmark = [
    pytest.mark.skipif(_SKIP, reason=f"{slice_mod.FARCHIVE_REL} not available"),
    pytest.mark.slow,
]

_EXPECTED_PACKET_COUNT = 44
_SALT = "test-audit-salt-0001"
_PSALT = "test-presentation-salt-0001"


@pytest.fixture(scope="module")
def _generated(tmp_path_factory) -> dict:
    out = tmp_path_factory.mktemp("rx_audit_packets")
    result = pkt.generate_packets(
        str(_FARCHIVE), out, salt=_SALT, presentation_salt=_PSALT, dpi=150, verify_rx=True
    )
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    unit_map = json.loads(result.unit_map_path.read_text(encoding="utf-8"))
    return {"out": out, "result": result, "manifest": manifest, "unit_map": unit_map}


def _forbidden_tokens(gen: dict) -> set[str]:
    """Every string a BLIND StageA packet must not contain (candidate / XML / RX / real claim id)."""
    out: Path = gen["out"]
    forbidden: set[str] = set()
    for cell in gen["manifest"]["cells"]:
        forbidden.add(cell["structural_address"])
        forbidden.add(cell["raw_xml_sha256"])  # the REFERENCE hash — never in a blind packet
    for audit_id, claim_id in gen["unit_map"]["mapping"].items():
        forbidden.add(claim_id)  # "HE N/2023 vp|unit:<locus>"
        he_id, _, unit_id = claim_id.partition("|")
        forbidden.add(he_id)
        forbidden.add(unit_id)
    for f in (out / "private" / "stage_b").glob("*.json"):
        env = json.loads(f.read_text(encoding="utf-8"))
        op = env["candidate_operation"]
        for key in ("action", "target_address_and_granularity", "payload_or_null"):
            val = op[key]
            if val:
                forbidden.add(str(val))
    return {t for t in forbidden if t and len(str(t)) >= 3}


def test_generates_exactly_the_44_frozen_rx_packets(_generated) -> None:
    assert _generated["result"].packet_count == _EXPECTED_PACKET_COUNT
    assert _generated["manifest"]["packet_count"] == _EXPECTED_PACKET_COUNT
    assert _generated["manifest"]["expected_rx_cell_count"] == _EXPECTED_PACKET_COUNT
    stage_a = sorted((_generated["out"] / "stage_a").iterdir())
    assert len(stage_a) == _EXPECTED_PACKET_COUNT
    stage_b = sorted((_generated["out"] / "private" / "stage_b").glob("*.json"))
    assert len(stage_b) == _EXPECTED_PACKET_COUNT
    # Every generated packet is one of the frozen census RX cells (exact set, no extras / drops).
    audit_ids = {d.name for d in stage_a}
    assert audit_ids == set(_generated["unit_map"]["mapping"].keys())
    assert len(audit_ids) == _EXPECTED_PACKET_COUNT


def test_stage_a_packets_are_blind(_generated) -> None:
    """No StageA packet leaks a candidate op / XML reference / RX status / census term / real id."""
    out: Path = _generated["out"]
    forbidden = _forbidden_tokens(_generated)
    census_terms = (
        "reference_exact",
        "reference exact",
        "corroborat",
        "census",
        "disposition_ledger",
        "xml_sha",
        "raw_xml",
    )
    violations: list[str] = []
    for packet_file in (out / "stage_a").rglob("packet.json"):
        text = packet_file.read_text(encoding="utf-8")
        low = text.lower()
        for tok in forbidden:
            if str(tok) in text:
                violations.append(f"{packet_file}: forbidden value {str(tok)[:32]!r}")
        for term in census_terms:
            if term in low:
                violations.append(f"{packet_file}: census/reference term {term!r}")
        # Filenames under the packet dir must not encode a forbidden token either.
        for child in packet_file.parent.iterdir():
            if any(str(tok) in child.name for tok in forbidden):
                violations.append(f"{child}: forbidden token in filename")
    assert violations == [], violations
    # The opaque handle is a salted digest (proven non-invertible in the round-trip test); it never
    # embeds the human he-id token, and it has the neutral hashed shape.
    for audit_id in _generated["unit_map"]["mapping"]:
        assert audit_id.startswith(pkt._AUDIT_ID_PREFIX)
        assert "HE " not in audit_id and "/2023" not in audit_id and "vp" not in audit_id
    # The blind access manifest grants source only (the compiler refuses a non-blind packet).
    for packet_file in (out / "stage_a").rglob("packet.json"):
        packet = json.loads(packet_file.read_text(encoding="utf-8"))
        am = packet["access_manifest"]
        assert am["blind"] is True
        assert set(am["granted_contexts"]) == {"source"}
        assert not ({"candidate", "reference"} & set(am["granted_contexts"]))


def test_unit_map_round_trips_and_is_the_only_mapping(_generated) -> None:
    """opaque<->claim round-trips; the mapping exists ONLY in the sealed private unit map."""
    out: Path = _generated["out"]
    unit_map = _generated["unit_map"]
    mapping = unit_map["mapping"]
    assert len(mapping) == _EXPECTED_PACKET_COUNT
    # Round-trip: re-deriving the audit_id from the (private) claim id + salt reproduces the handle.
    for audit_id, claim_id in mapping.items():
        assert pkt._audit_id(unit_map["audit_id_salt"], claim_id) == audit_id
    # Injective both ways (a bijection opaque<->claim).
    assert len(set(mapping.values())) == _EXPECTED_PACKET_COUNT
    # The presentation order is a salted permutation of exactly the handles.
    order = unit_map["presentation_order"]
    assert sorted(order) == sorted(mapping.keys())
    assert len(set(order)) == _EXPECTED_PACKET_COUNT
    # The claim ids (which name the HE) appear NOWHERE under stage_a — only in the private map.
    claim_blob = "\n".join(mapping.values())
    for packet_file in (out / "stage_a").rglob("packet.json"):
        text = packet_file.read_text(encoding="utf-8")
        for claim_id in mapping.values():
            assert claim_id not in text
    assert all(("|unit:" in c) for c in mapping.values())  # HE-qualified real claim id
    assert claim_blob  # sanity


def test_render_provenance_is_content_addressed(_generated) -> None:
    """packet_root re-derives from the rendered material; each image sha256 matches its PNG bytes."""
    out: Path = _generated["out"]
    for packet_dir in sorted((out / "stage_a").iterdir()):
        packet = json.loads((packet_dir / "packet.json").read_text(encoding="utf-8"))
        prov = packet["render_provenance"]
        # Independent renderer recorded.
        assert prov["renderer"] == "poppler-pdftocairo"
        assert prov["renderer_independent_of_reading_backend"] is True
        assert packet["renderer_toolchain_ids"][0].startswith("renderer:poppler-pdftocairo@")
        # Each image's stored digest matches the PNG file bytes on disk.
        for img in prov["images"]:
            png = (packet_dir / img["filename"]).read_bytes()
            assert pkt._sha256_hex(png) == img["image_sha256"]
        # The packet root re-derives deterministically from the material fields.
        recomputed = pkt._sha256_hex(
            pkt._canon(
                {
                    "images": prov["images"],
                    "raw_pdf_sha256": prov["raw_pdf_sha256"],
                    "dpi": prov["dpi"],
                    "granularity": prov["granularity"],
                    "region_ids": packet["source_region_ids"],
                }
            )
        )
        assert recomputed == packet["packet_root"]
        # At least the covering page is rendered; region ids are neutral (no locators).
        assert prov["rendered_pages_1based"]
        assert all(rid.startswith("region-") for rid in packet["source_region_ids"])


def test_stage_b_envelopes_carry_the_neutral_material_fields(_generated) -> None:
    """Every StageB candidate op is the six neutral MATERIAL_FIELDS (matches the compiler contract)."""
    out: Path = _generated["out"]
    stage_b = sorted((out / "private" / "stage_b").glob("*.json"))
    assert len(stage_b) == _EXPECTED_PACKET_COUNT
    audit_ids = {d.name for d in (out / "stage_a").iterdir()}
    for f in stage_b:
        env = json.loads(f.read_text(encoding="utf-8"))
        assert env["audit_id"] in audit_ids
        op = env["candidate_operation"]
        assert set(op.keys()) == set(pkt.MATERIAL_FIELDS)
        assert op["operation_present"] is True
        assert op["action"]  # a real op verb
        assert isinstance(op["qualifiers_and_scope"], list)
        # The pre-seal id content-addresses exactly the candidate record.
        assert env["envelope_pre_seal_id"] == pkt._sha256_hex(pkt._canon(op))


def test_stage_a_template_has_the_fifteen_blind_fields(_generated) -> None:
    """The StageA response template exposes the 15 blind-derivation fields (packet-bound pre-filled)."""
    out: Path = _generated["out"]
    for packet_dir in sorted((out / "stage_a").iterdir()):
        packet = json.loads((packet_dir / "packet.json").read_text(encoding="utf-8"))
        tmpl = packet["stage_a_response_template"]
        for f in pkt.STAGE_A_TEMPLATE_FIELDS:
            assert f in tmpl
        # Packet-bound fields are pre-filled; the derivation fields are blank for the editor.
        assert tmpl["audit_id"] == packet["audit_id"]
        assert tmpl["packet_root"] == packet["packet_root"]
        assert tmpl["source_region_ids"] == packet["source_region_ids"]
        assert tmpl["readability"] is None
        assert tmpl["operation_present"] is None
        assert tmpl["action"] == ""
        assert tmpl["signature"] == ""
