"""Dataclass → mapping projection for offline audits outside the core waist.

Core and Finland hard-forbid ``dataclasses.asdict`` / ``fields`` and dynamic
``getattr`` (discipline ratchets). Offline identity/leak audits still need a
named field walk over frozen carriers. This substrate helper owns that
reflective projection so core can call a typed seam without reintroducing
reflection into the semantic waist.
"""

from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from typing import Any


def dataclass_as_mapping(value: object) -> Mapping[str, Any]:
    """Project a dataclass instance to a nested name→value mapping.

    Nested dataclass fields stay named (same contract as ``dataclasses.asdict``)
    so audit paths like ``attrs.source_rule_id`` remain recoverable. Rejects
    types and non-dataclass values.
    """
    if isinstance(value, type) or not is_dataclass(value):
        raise TypeError(
            "dataclass_as_mapping requires a dataclass instance, "
            f"got {type(value).__name__}"
        )
    return asdict(value)
