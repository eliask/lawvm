from __future__ import annotations

import json
from pathlib import Path

from lawvm.poland.relations import PLRelationDisposition, audit_poland_relations


_DETAIL = "https://api.sejm.gov.pl/eli/acts/DU/2020/1280"
_FIXTURE = Path("tests/fixtures/poland/eli_detail_2020_1280.json")


class _Archive:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads

    def locators(self, pattern: str = "%") -> list[str]:
        return sorted(self.payloads)

    def get(self, locator: str) -> bytes | None:
        return self.payloads.get(locator)


def test_relation_audit_keeps_target_absence_typed() -> None:
    payload = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    payload["references"]["Tekst jednolity dla aktu"] = [{"id": "DU/2017/1591"}]
    archive = _Archive({_DETAIL: json.dumps(payload).encode("utf-8")})

    report = audit_poland_relations(archive)

    row = next(row for row in report.rows if row.category == "Tekst jednolity dla aktu")
    assert row.disposition is PLRelationDisposition.TARGET_ABSENT
    assert row.rule_id == "POLAND.RELATION.TARGET_ABSENT"
    assert report.to_jsonable()["replay_authorized"] is False
