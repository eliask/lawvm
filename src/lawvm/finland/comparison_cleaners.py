"""Shared replay/oracle comparison text cleaning for Finland structural review."""
import re

from lawvm.finland.oracle_comparison import (
    finlex_oracle_relayout_text_key,
    normalize_finlex_oracle_comparison_text,
)

_CLEAN_RE = re.compile(r"[^a-z0-9äöå]")


def _normalize(t: str) -> str:
    return normalize_finlex_oracle_comparison_text(t, strip_editorial=True)


def clean_comparison_text(t: str) -> str:
    return _CLEAN_RE.sub("", _normalize(t).lower())


def clean_oracle_section_text(t: str, *, lang: str = "fi") -> str:
    del lang
    return finlex_oracle_relayout_text_key(t)
