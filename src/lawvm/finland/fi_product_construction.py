"""Maintained public seam for constructing Finland replay products.

This module deliberately delegates to the canonical product builder.  It is
an explicit boundary for tools that need the complete product dossier,
including materialization-stage accounting; it is not a second product
engine or a generic replay facade.
"""

from lawvm.finland.replay_products import build_replay_products

__all__ = ["build_replay_products"]
