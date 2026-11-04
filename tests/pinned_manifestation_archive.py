"""Witness-scoped pinned-manifestation archive view for retained oracle bytes.

An upstream consolidated republication legitimately advances a locator's
current manifestation while retaining the earlier manifestation in the same
locator lineage. A witness authored against the earlier manifestation must
consume THOSE bytes — not "whatever is current now" — or the pin proves
mere retention while the checked attempt silently consumes drifted content.

``PinnedManifestationArchive`` wraps a live ``farchive.Farchive``: a
``get()`` on the pinned locator resolves the archive's own temporal read at
the pinned span's ``observed_from`` instant — i.e. exactly the manifestation
that was current when the witness was authored. Every other member —
``locators``, ``resolve``, ``history``, ``read``, and ``get`` on every other
locator — delegates unchanged so the live archive and its republication
remain visible evidence. The wrapper is a test-side view; it mints no legal
claim and alters no production behavior.
"""

import datetime as dt
from typing import Any

from farchive import Farchive


class PinnedManifestationArchive:
    """``Farchive`` view pinning one locator's ``get`` to its retained span."""

    def __init__(
        self,
        archive: Farchive,
        *,
        pinned_locator: str,
        pinned_at: dt.datetime,
    ) -> None:
        if type(pinned_locator) is not str or not pinned_locator:
            raise TypeError("pinned manifestation locator required")
        if type(pinned_at) is not dt.datetime:
            raise TypeError("pinned manifestation observation instant required")
        self._delegate = archive
        self._pinned_locator = pinned_locator
        self._pinned_at = pinned_at

    def get(
        self,
        locator: str,
        *,
        at: dt.datetime | None = None,
    ) -> bytes | None:
        if locator == self._pinned_locator and at is None:
            return self._delegate.get(locator, at=self._pinned_at)
        if at is not None:
            return self._delegate.get(locator, at=at)
        return self._delegate.get(locator)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._delegate, name)
