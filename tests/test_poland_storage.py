from __future__ import annotations

import pytest
from typing import cast

from lawvm.poland.storage import PLStorageClass, classify_poland_payload, poland_storage_class


@pytest.mark.parametrize(
    ("payload", "expected"),
    (
        (b"", PLStorageClass.EMPTY),
        (b"%PDF-1.7\r\n", PLStorageClass.PDF),
        (b"PK\x03\x04archive", PLStorageClass.ZIP),
        (b"<!doctype html><html><body>x</body></html>", PLStorageClass.HTML),
        (b"<?xml version='1.0'?><root />", PLStorageClass.XML),
        (b'{"ok": true}', PLStorageClass.JSON),
        (b"plain Polish text\n", PLStorageClass.TEXT),
        (b"\x00\xff\x00\xff", PLStorageClass.BINARY),
    ),
)
def test_poland_payload_classifier_is_total(payload: bytes, expected: PLStorageClass) -> None:
    result = classify_poland_payload(payload)
    assert result.storage_class is expected
    assert result.rule_id.startswith("POLAND.STORAGE.")
    assert poland_storage_class(payload) == expected.value


def test_leading_json_delimiter_without_valid_json_stays_text() -> None:
    result = classify_poland_payload(b"[not actually json]\n")
    assert result.storage_class is PLStorageClass.TEXT


def test_poland_payload_classifier_requires_bytes() -> None:
    with pytest.raises(TypeError, match="expects bytes"):
        classify_poland_payload(cast(bytes, "text"))
