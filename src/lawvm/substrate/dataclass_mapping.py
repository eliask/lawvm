"""Dataclass → mapping projection for offline audits outside the core waist.

Core and Finland hard-forbid ``dataclasses.asdict`` / ``fields`` and dynamic
``getattr`` (discipline ratchets). Offline identity/leak audits still need a
named field walk over frozen carriers. This substrate helper owns that
reflective projection so core can call a typed seam without reintroducing
reflection into the semantic waist.
"""

from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from typing import Any


def dataclass_as_mapping(value: object) -> Mapping[str, Any]:
    """Project one dataclass instance to a shallow name→value mapping.

    The returned mapping owns its top-level container, while field values remain
    owned by the dataclass.  In particular, this does not deep-copy read-only
    carriers such as ``FrozenDict`` (whose mapping-proxy backing store cannot be
    copied by ``dataclasses.asdict``).  The audit walker deliberately traverses
    nested dataclasses and mappings after this seam, preserving their typed
    ownership and named paths.  Rejects types and non-dataclass values.
    """
    if isinstance(value, type) or not is_dataclass(value):
        raise TypeError(
            "dataclass_as_mapping requires a dataclass instance, "
            f"got {type(value).__name__}"
        )
    # ``fields`` is deliberately confined to this substrate adapter.  Keeping
    # the projection shallow avoids ``asdict``'s recursive deepcopy and ensures
    # the next audit step, rather than this adapter, owns nested traversal.
    return {field.name: getattr(value, field.name) for field in fields(value)}
