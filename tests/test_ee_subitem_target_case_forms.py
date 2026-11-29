"""EE subitem targets read the ``alampunkt`` case forms as a suffix alternation.

The subitem pattern was written ``alampunkt[i|is]?``: a character class that
matches one of ``i``, ``|`` or ``s``. ``alampunktis 2`` (inessive) therefore did
not match and the target stopped at the item, while ``alampunkts 2`` did.
"""

import pytest

from lawvm.core.ir import LegalAddress
from lawvm.estonia.peg import parse_target


@pytest.mark.parametrize("surface", ["alampunkt", "alampunkti", "alampunktis", "alampunktist", "alampunktiga"])
def test_subitem_case_forms_are_read_as_a_suffix_alternation(surface: str) -> None:
    target = parse_target(f"paragrahvi 7 lõike 1 punkti 3 {surface} 2 tunnistatakse kehtetuks")

    assert target == LegalAddress(
        path=(("section", "7"), ("subsection", "1"), ("item", "3"), ("subitem", "2"))
    )


@pytest.mark.parametrize("surface", ["alampunkt|", "alampunkts"])
def test_character_class_artifacts_are_not_subitem_forms(surface: str) -> None:
    target = parse_target(f"paragrahvi 7 lõike 1 punkti 3 {surface} 2 tunnistatakse kehtetuks")

    assert target == LegalAddress(path=(("section", "7"), ("subsection", "1"), ("item", "3")))
