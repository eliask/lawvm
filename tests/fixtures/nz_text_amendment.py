"""Archived originals for tests that exercise NZ wording substitutions."""
import json

from lxml import etree

from lawvm.core.xml_parse import parse_corpus_xml


def xml_version(work_id: str, day: str, source: bytes) -> dict[str, bytes]:
    version = f"{work_id}_en_{day}"
    url = f"https://www.legislation.govt.nz/{work_id.replace('_', '/')}/en/{day}.xml"
    return {
        f"https://api.legislation.govt.nz/v0/versions/{version}/": json.dumps({
            "version_id": version, "formats": [{"type": "xml", "url": url}],
        }).encode(),
        url: source,
    }


def amendment_xml(citation: str, instruction: str) -> bytes:
    return f"""<act><body><prov id="A3"><label>3</label><prov.body><para><text>
        <citation jurisdiction="nz"><extref href="target">{citation}</extref></citation>
        is amended by {instruction}.
        </text></para></prov.body></prov></body></act>""".encode()


def with_history_note(
    xml: bytes, target_id: str, citation: str, *, date: str = "2019-10-24", href: str = "A3",
    operation: str = "amended",
) -> bytes:
    root = parse_corpus_xml(xml)
    target, = (node for node in root.iter() if node.get("id") == target_id)
    note = etree.SubElement(etree.SubElement(target, "notes"), "history-note")
    etree.SubElement(note, "amended-provision").text = citation
    etree.SubElement(note, "amending-operation").text = operation
    etree.SubElement(note, "amendment-date").text = date
    etree.SubElement(note, "amending-provision", href=href).text = "section 3"
    law = etree.SubElement(note, "amending-leg")
    law.text = "Example Amendment Act 2019"
    law.tail = f"{citation}: {operation} by section 3 of the Example Amendment Act 2019 (2019 No 5)."
    return etree.tostring(root)
