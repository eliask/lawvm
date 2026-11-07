"""Jurisdiction adapters for the universal LawVM API surface.

The wire contract is jurisdiction-neutral. Jurisdiction quirks — Finlex's
``fin``/``swe`` locator language segments, Finnish ``luku``/``osa`` label
suffixes, finlex URL shapes, the ``sd-cons`` snapshot id format — live HERE, in
the ``fi`` adapter, never in the API contract. New jurisdictions add an adapter
without reshaping the API (AGENTS.md §2.3: a frontend must not grow a hidden
kernel; the API must not grow jurisdiction-shaped types).

The ``eId`` carried by each source node identifies one occurrence in the
selected source manifestation.  It is retained as source evidence only and
must not be assumed to align Finnish and Swedish expressions.  The
``address`` is the jurisdiction-canonical ``kind:label`` form the adapter's
label normalizer produces and is the semantic comparison waist.
"""

from typing import Any, Protocol

from lawvm.core.expression_account import LanguageTag
from lawvm.finland.language import (
    FinlandExpressionLanguage,
    finlex_language_to_tag,
    language_tag_to_finlex,
)

# Keep the versioned consolidated-snapshot locator parsing in the adapter: the
# ``sd-cons/{sid}/fin@{version}/main.xml`` shape is a Finlex convention.

class UnsupportedJurisdictionError(ValueError):
    """The requested jurisdiction has no adapter. Maps to a typed outcome."""

    def __init__(self, jurisdiction: str) -> None:
        self.jurisdiction = jurisdiction
        super().__init__(f"jurisdiction {jurisdiction!r} is not supported")


class JurisdictionAdapter(Protocol):
    """Per-jurisdiction source/document adapters used by the API service."""

    @property
    def jurisdiction(self) -> str: ...
    @property
    def default_language(self) -> str: ...

    def canonical_work_id(self, work_id: str) -> str: ...
    def engine_work_id(self, work_id: str) -> str: ...
    def source_locator(self, engine_id: str, language: str) -> str | None: ...
    def language_codes(self) -> tuple[str, ...]: ...
    def label_postprocessor(self, language: str) -> Any: ...
    def parse_document(self, xml: bytes, language: str) -> Any: ...
    def current_url(self, canonical_id: str, engine_id: str) -> str: ...
    def amendment_url(self, canonical_id: str, engine_id: str) -> str: ...
    def snapshot_locator_prefix(self, engine_id: str) -> str | None: ...
    def parse_snapshot_locator(self, locator: str) -> tuple[str, str, str | None] | None: ...


class _FiAdapter:
    """Finland adapter — owns the Finlex conventions, not the API contract."""

    jurisdiction = "fi"
    default_language = "fi"
    _LANGUAGES: tuple[str, ...] = tuple(
        language.value
        for language in (FinlandExpressionLanguage.FI, FinlandExpressionLanguage.SV)
    )

    def canonical_work_id(self, work_id: str) -> str:
        from lawvm.finland.statute_id import canonical_statute_id

        return canonical_statute_id(work_id)

    def engine_work_id(self, work_id: str) -> str:
        from lawvm.finland.statute_id import engine_statute_id

        return engine_statute_id(work_id)

    def source_locator(self, engine_id: str, language: str) -> str | None:
        if language not in self._LANGUAGES:
            return None
        code = language_tag_to_finlex(LanguageTag(value=language))
        return f"finlex://sd/{engine_id}/{code}/main.xml"

    def language_codes(self) -> tuple[str, ...]:
        return self._LANGUAGES

    def label_postprocessor(self, language: str) -> Any:
        from lawvm.finland.helpers import _fi_label_postprocessor, _sv_label_postprocessor

        if language == "fi":
            return _fi_label_postprocessor
        if language == "sv":
            # Mirror of the Finnish normalizer (chapter "Kap.", part
            # "avdelningen"), so sv addresses match the fi canonical form.
            return _sv_label_postprocessor
        return None

    def parse_document(self, xml: bytes, language: str) -> Any:
        from lawvm.core.xml_parse import parse_corpus_xml
        from lawvm.finland.xml_ir import fi_xml_to_ir_node

        root = parse_corpus_xml(xml)
        body = root.find(".//{*}body")
        if body is None:
            body = root
        return fi_xml_to_ir_node(body, self.label_postprocessor(language))

    def current_url(self, canonical_id: str, engine_id: str) -> str:
        from lawvm.finland.transition_graph_profile import fi_current_statute_url

        return fi_current_statute_url(canonical_id, engine_id)

    def amendment_url(self, canonical_id: str, engine_id: str) -> str:
        from lawvm.finland.transition_graph_profile import fi_amendment_url

        return fi_amendment_url(canonical_id, engine_id)

    def snapshot_locator_prefix(self, engine_id: str) -> str | None:
        return f"sd-cons/{engine_id}/"

    def parse_snapshot_locator(self, locator: str) -> tuple[str, str, str | None] | None:
        from lawvm.finland.consolidated_artifacts import parse_versioned_consolidated_main_locator

        parts = parse_versioned_consolidated_main_locator(locator)
        if parts is None:
            return None
        try:
            wire = finlex_language_to_tag(parts.lang).value
        except ValueError:
            # Unsupported external locator language: this parser's contract is
            # an optional locator match, so an unknown code is a typed miss,
            # not a guessed language or a propagated archive exception.
            return None
        # Wire id uses the API language code (fi/sv), never the archive's fin/swe.
        return wire, f"{wire}@{parts.version}", _snapshot_date_best_effort(parts.version)


def _snapshot_date_best_effort(version: str) -> str | None:
    """Best-effort YYYYMMDD -> YYYY-MM-DD; None when the version code is opaque."""
    if len(version) == 8 and version.isdigit():
        candidate = f"{version[0:4]}-{version[4:6]}-{version[6:8]}"
        try:
            import datetime as _dt

            _dt.date.fromisoformat(candidate)
            return candidate
        except ValueError:
            return None
    return None


_ADAPTERS: dict[str, JurisdictionAdapter] = {"fi": _FiAdapter()}


def adapter_for(jurisdiction: str) -> JurisdictionAdapter:
    adapter = _ADAPTERS.get((jurisdiction or "").strip().lower())
    if adapter is None:
        raise UnsupportedJurisdictionError(jurisdiction)
    return adapter


def supported_jurisdictions() -> tuple[str, ...]:
    return tuple(sorted(_ADAPTERS))
