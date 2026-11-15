"""Shared replay/oracle comparison text cleaning for Finland structural review."""

from lawvm.finland.oracle_comparison import (
    finlex_oracle_relayout_text_key,
    normalize_finlex_oracle_comparison_text,
)
from lawvm.core.regex_safety import compile_classifier_regex

_CLEAN_RE = compile_classifier_regex(
    r"[^a-z0-9äöå]",
    classifier_id="finland.comparison_cleaners.CLEAN_RE",
    enable_prefilter=False,
)


def _normalize(t: str) -> str:
    return normalize_finlex_oracle_comparison_text(t, strip_editorial=True)


def clean_comparison_text(t: str) -> str:
    return _CLEAN_RE.sub("", _normalize(t).lower())


def clean_oracle_section_text(t: str, *, lang: str = "fi") -> str:
    del lang
    return finlex_oracle_relayout_text_key(t)
