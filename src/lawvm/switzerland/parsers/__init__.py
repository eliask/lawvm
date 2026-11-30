"""Independent Swiss language parsers."""

from lawvm.switzerland.parsers.de import parse_de_clause, parse_de_document
from lawvm.switzerland.parsers.fr import parse_fr_clause, parse_fr_document
from lawvm.switzerland.parsers.it import parse_it_clause, parse_it_document
from lawvm.switzerland.sources import CHLanguage

DOCUMENT_PARSERS = {
    CHLanguage.DE: parse_de_document,
    CHLanguage.FR: parse_fr_document,
    CHLanguage.IT: parse_it_document,
}

__all__ = [
    "parse_de_clause",
    "parse_de_document",
    "parse_fr_clause",
    "parse_fr_document",
    "parse_it_clause",
    "parse_it_document",
]
