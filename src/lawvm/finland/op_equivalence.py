"""Finnish reading and comparison folds for discretionary compound hyphens."""
from lawvm.core.dehyphenate import CompoundSeamLexicon, dehyphenate as _core_dehyphenate
from lawvm.core.op_equivalence import (  # noqa: F401  explicit names (incl. non-public helper)
    NON_MASKING_FOLDS,
    EncodingFold,
    FoldProfile,
    MASKING_RISK_FOLDS,
    TextEquivalence,
    _canonicalize_text as _core_canonicalize,
    non_masking_equivalence,
    non_masking_fold_set_fingerprint,
    make_fold_profile,
    masking_risk_folds_fired,
    text_equivalence as _core_equivalence,
)

FI_FOLD_PROFILE = make_fold_profile(
    compound_seams=CompoundSeamLexicon(
        conjunctions=frozenset({"ja", "tai", "sekä", "eikä", "että"}),
        vowels=frozenset("aeiouyäö"),
    )
)
DEFAULT_FOLD_PROFILE = FI_FOLD_PROFILE


def dehyphenate(text: str) -> str:
    return _core_dehyphenate(text, FI_FOLD_PROFILE.compound_seams)


def _canonicalize_text(
    text: str, profile: FoldProfile = FI_FOLD_PROFILE
) -> tuple[str, frozenset[EncodingFold]]:
    return _core_canonicalize(text, profile)


def text_equivalence(
    left: str, right: str, profile: FoldProfile = FI_FOLD_PROFILE
) -> TextEquivalence:
    return _core_equivalence(left, right, profile)


__all__ = [
    "FI_FOLD_PROFILE",
    "dehyphenate",
    "NON_MASKING_FOLDS",
    "DEFAULT_FOLD_PROFILE",
    "EncodingFold",
    "FoldProfile",
    "MASKING_RISK_FOLDS",
    "TextEquivalence",
    "_canonicalize_text",
    "non_masking_equivalence",
    "non_masking_fold_set_fingerprint",
    "make_fold_profile",
    "masking_risk_folds_fired",
    "text_equivalence",
]
