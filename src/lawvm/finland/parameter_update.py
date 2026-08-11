"""Canonical FI parameter-update recognizer.

The FI--FI divergence ledger uses quantity/date/modality changes as a
prioritisation lane, not as an oracle-driven replay shortcut.  This module is
the owning parser for the narrow case where the Finnish clause parser has
already produced a typed :class:`TextPatchSpec`: it recognises only an exact
before/after parameter pair and returns a neutral ``ParameterUpdateSpec``
carrier.  Everything else remains an ordinary text patch or an unproved
salience residual.
"""

from __future__ import annotations

import hashlib
from typing import Final, Literal, cast

from lawvm.core.ir import ParameterUpdateSpec, TextPatchSpec
from lawvm.finland.fi_dates import FiDateForm, match_fi_date


FI_PARAMETER_UPDATE_PARSER_RULE_ID: Final[str] = (
    "fi.fi.parameter_source_parser.v1"
)

_MODALITY_FORMS: Final[frozenset[str]] = frozenset(
    {
        "saa",
        "ei saa",
        "voidaan",
        "ei voida",
        "tulee",
        "ei tule",
        "on oikeus",
        "ei ole oikeutta",
        "on velvollinen",
        "ei ole velvollinen",
        "on kielletty",
        "ei ole kielletty",
    }
)


def _canonical_integer(text: str) -> str | None:
    """Return an exact integer spelling with Finnish grouping separators.

    The recognizer intentionally does not guess units, decimals, currencies,
    or malformed punctuation.  Both the ordinary ungrouped spelling (for
    example ``4000``) and the Finnish grouped spelling (``4 000``) are
    source-faithful integer forms.  A value outside this small grammar remains
    a normal text patch and therefore keeps the D7 proof requirement open.
    """

    folded = " ".join(text.replace("\u00a0", " ").replace("\u202f", " ").split())
    if not folded:
        return None
    groups = folded.split(" ")
    if not all(group.isdigit() for group in groups):
        return None
    if len(groups) == 1:
        return groups[0]
    if len(groups[0]) > 3:
        return None
    if any(len(group) != 3 for group in groups[1:]):
        return None
    return "".join(groups)


def _canonical_date(text: str) -> str | None:
    folded = " ".join(text.split()).strip()
    if not folded:
        return None
    match = match_fi_date(
        folded,
        forms={
            FiDateForm.ESSIVE,
            FiDateForm.ALLATIVE,
            FiDateForm.DOTTED,
            FiDateForm.YEAR_END,
        },
    )
    if match is None or folded[match.start : match.end] != folded:
        return None
    return match.value.isoformat()


def _canonical_modality(text: str) -> str | None:
    folded = " ".join(text.split()).casefold().strip(" .,:;")
    return folded if folded in _MODALITY_FORMS else None


def _parameter_values(before: str, after: str) -> tuple[str, str, str] | None:
    if before == after:
        return None
    before_integer = _canonical_integer(before)
    after_integer = _canonical_integer(after)
    if before_integer is not None and after_integer is not None:
        return "quantity", before_integer, after_integer

    before_date = _canonical_date(before)
    after_date = _canonical_date(after)
    if before_date is not None and after_date is not None:
        return "date", before_date, after_date

    before_modality = _canonical_modality(before)
    after_modality = _canonical_modality(after)
    if before_modality is not None and after_modality is not None:
        return "modality", before_modality, after_modality
    return None


def parameter_update_spec_for_text_patch(
    patch: TextPatchSpec,
) -> ParameterUpdateSpec | None:
    """Recognise one exact typed text-patch parameter pair.

    Deletions have no typed after-value and are intentionally left unproved.
    The returned carrier is evidence only; the text patch remains the sole
    replay operation.
    """

    if patch.replacement is None:
        return None
    values = _parameter_values(patch.selector.match_text, patch.replacement)
    if values is None:
        return None
    kind, before_value, after_value = values
    digest = hashlib.sha256(
        "\x00".join((kind, before_value, after_value)).encode("utf-8")
    ).hexdigest()
    return ParameterUpdateSpec(
        rule_id=FI_PARAMETER_UPDATE_PARSER_RULE_ID,
        kind=cast(Literal["quantity", "date", "modality"], kind),
        before_value=before_value,
        after_value=after_value,
        source_clause_digest=digest,
    )


__all__ = [
    "FI_PARAMETER_UPDATE_PARSER_RULE_ID",
    "parameter_update_spec_for_text_patch",
]
