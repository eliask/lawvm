"""Independent Swiss language parsers."""

from lawvm.switzerland.parsers import de, fr, it
from lawvm.switzerland.parsers.de import parse_de_clause, parse_de_document
from lawvm.switzerland.parsers.fr import parse_fr_clause, parse_fr_document
from lawvm.switzerland.parsers.it import parse_it_clause, parse_it_document
from lawvm.switzerland.sources import CHLanguage

REPEAL_GRAMMARS = {
    CHLanguage.DE: de.REPEAL_GRAMMAR,
    CHLanguage.FR: fr.REPEAL_GRAMMAR,
    CHLanguage.IT: it.REPEAL_GRAMMAR,
}

__all__ = [
    "parse_de_clause",
    "parse_de_document",
    "parse_fr_clause",
    "parse_fr_document",
    "parse_it_clause",
    "parse_it_document",
]
