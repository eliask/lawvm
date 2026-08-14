"""Format-aware storage classes for the Polish acquisition archive.

The farchive storage class is a compression-policy label, not legal authority.
It is derived from the fetched bytes so a misleading upstream resource name
cannot put a PDF into a JSON dictionary (``text_file`` is one real example).
The classifier is deliberately conservative and total: every payload receives
one class, including empty and binary/unknown payloads.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum


class PLStorageClass(StrEnum):
    """Compression-policy classes used by ``data/poland.farchive``."""

    EMPTY = "empty"
    PDF = "pdf"
    HTML = "html"
    XML = "xml"
    JSON = "json"
    ZIP = "zip"
    TEXT = "text"
    BINARY = "binary"


@dataclass(frozen=True, slots=True)
class PLStorageClassification:
    """One byte-format classification and its named deterministic rule."""

    storage_class: PLStorageClass
    rule_id: str


def _without_bom_and_padding(data: bytes) -> bytes:
    return data.lstrip(b"\xef\xbb\xbf\x00 \t\r\n")


def classify_poland_payload(data: bytes) -> PLStorageClassification:
    """Classify one payload for farchive compression policy.

    The class is derived from bounded magic/encoding checks.  A leading JSON
    delimiter is accepted as the JSON class after a full JSON decode, so a
    plain-text file that merely starts with ``[``/``{`` remains ``text``.
    """

    if type(data) is not bytes:
        raise TypeError(f"Poland storage classifier expects bytes, got {type(data).__name__}")
    if not data:
        return PLStorageClassification(PLStorageClass.EMPTY, "POLAND.STORAGE.EMPTY")
    if data.startswith(b"%PDF-"):
        return PLStorageClassification(PLStorageClass.PDF, "POLAND.STORAGE.PDF_MAGIC")
    if data.startswith(b"PK\x03\x04"):
        return PLStorageClassification(PLStorageClass.ZIP, "POLAND.STORAGE.ZIP_MAGIC")

    stripped = _without_bom_and_padding(data)
    lower = stripped[:4096].lower()
    if (
        lower.startswith(b"<!doctype html")
        or b"<html" in lower[:512]
        or b"<head" in lower[:512]
    ):
        return PLStorageClassification(PLStorageClass.HTML, "POLAND.STORAGE.HTML_MARKUP")
    if stripped.startswith(b"<?xml"):
        return PLStorageClassification(PLStorageClass.XML, "POLAND.STORAGE.XML_DECLARATION")

    if stripped.startswith((b"{", b"[")):
        try:
            json.loads(stripped)
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
        else:
            return PLStorageClassification(PLStorageClass.JSON, "POLAND.STORAGE.JSON_DECODED")

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return PLStorageClassification(PLStorageClass.BINARY, "POLAND.STORAGE.BINARY_UTF8_REJECTED")
    prefix = text[:4096]
    control_count = sum(1 for char in prefix if ord(char) < 32 and char not in "\r\n\t")
    if control_count <= max(2, len(prefix) // 100):
        return PLStorageClassification(PLStorageClass.TEXT, "POLAND.STORAGE.UTF8_TEXT")
    return PLStorageClassification(PLStorageClass.BINARY, "POLAND.STORAGE.BINARY_CONTROL_DENSITY")


def poland_storage_class(data: bytes) -> str:
    """Return the farchive ``storage_class`` value for a payload."""

    return classify_poland_payload(data).storage_class.value


__all__ = [
    "PLStorageClass",
    "PLStorageClassification",
    "classify_poland_payload",
    "poland_storage_class",
]
