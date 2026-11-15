"""Finnish transition-graph export profile."""
import re
from lawvm.core.regex_safety import compile_classifier_regex
from collections.abc import Mapping
from typing import cast

from lawvm.core.ir import LegalAddress, ProvisionTimeline
from lawvm.corpus_store import CorpusStore
from lawvm.finland.statute_id import canonical_statute_id, engine_statute_id
from lawvm.substrate.transition_graph_export_profile import (
    CommencementDateResolver,
    SourceReferenceExtractor,
    TransitionGraphExportProfile,
)

_HE_HREF_RE = compile_classifier_regex(
    r"/akn/fi/doc/government-proposal/(\d{4})/(\d{1,4}-\d{1,4}|\d{1,4})",
    classifier_id="finland.transition_graph_profile.HE_HREF_RE",
    enable_prefilter=True,
)
_HE_TEXT_RE = compile_classifier_regex(r"\bHE\s{1,4}(\d{1,4}-\d{1,4}|\d{1,4})/(\d{4})\s{0,4}vp", re.IGNORECASE, classifier_id="fi.transition_graph_profile.he_text_re")

def fi_current_statute_url(_canonical_id: str, engine_id: str) -> str:
    year, sep, num = engine_id.partition("/")
    if not sep or not year or not num:
        return ""
    return f"https://www.finlex.fi/fi/lainsaadanto/{year}/{num}"


def fi_amendment_url(_canonical_id: str, engine_id: str) -> str:
    year, sep, num = engine_id.partition("/")
    if not sep or not year or not num:
        return ""
    return f"https://www.finlex.fi/fi/lainsaadanto/saadoskokoelma/{year}/{num}"


def extract_fi_source_reference(corpus: CorpusStore, engine_source_id: str) -> str:
    """Return the first Finnish HE reference attached to an amendment source.

    log_emitter sanctioned (iter3 W2 §3.2 STOP-and-report, applies to BOTH
    swallows below): this function is wired as the ``source_reference`` callback
    on ``TransitionGraphExportProfile`` (see line ~112 in this file). That
    profile's callable type is ``SourceReferenceExtractor = Callable[[object, str], str]``
    (public contract in ``tools/transition_graph_profile.py``). Adding a
    ``findings_out`` parameter to this function would change the public callback
    signature and ripple through the export-profile type and all its consumers
    (signature blast across 2 modules + the viewer). Per ``core/named_swallow.py``
    docstring's IO/utility-boundary sanctioned use, the swallows stay on
    log_emitter (stderr WARNING); per-statute evidence-ledger reach for the
    transition-graph export is Wave-N+1 work for the orchestrator.
    """
    try:
        amendment_xml = corpus.read_amendment(engine_source_id)
    except Exception as exc:
        # Unexpected corpus-read failure: previously ``return ""`` silently
        # swallowed; now route through ``named_swallow`` so a typed Finding is
        # logged at WARNING with the engine_source_id as ``clause_text``
        # (AGENTS.md §1.10 — never silent).
        from lawvm.core.named_swallow import build_named_swallow_finding, log_emitter

        log_emitter()(
            build_named_swallow_finding(
                rule_id="fi_transition_graph_extract_source_reference_read_amendment",
                exception=exc,
                op_id=None,
                clause_text=f"engine_source_id={engine_source_id}",
                jurisdiction="fi",
                source_artifact=engine_source_id,
            )
        )
        return ""
    if not amendment_xml:
        return ""
    try:
        text = amendment_xml.decode("utf-8", "ignore")
    except Exception as exc:
        # Unexpected decode failure (rare; ``decode(errors="ignore")`` almost
        # never raises): previously ``return ""`` silently swallowed; now route
        # through ``named_swallow`` so a typed Finding is logged at WARNING
        # with the bytes-length as ``clause_text`` (AGENTS.md §1.10 — never silent).
        from lawvm.core.named_swallow import build_named_swallow_finding, log_emitter

        log_emitter()(
            build_named_swallow_finding(
                rule_id="fi_transition_graph_extract_source_reference_decode",
                exception=exc,
                op_id=None,
                clause_text=f"amendment_xml len={len(amendment_xml) if amendment_xml else 0} bytes",
                jurisdiction="fi",
                source_artifact=engine_source_id,
            )
        )
        return ""
    # lawvm-regex: owning_parser AKN HE-proposal href parse from amendment XML for viewer/export enrichment, structured attribute not prose
    match = _HE_HREF_RE.search(text)
    if match:
        return f"HE {match.group(2)}/{match.group(1)} vp"
    # lawvm-regex: witness_only fallback 'HE N/YYYY vp' citation surface for export display only, no replay/op effect
    text_match = _HE_TEXT_RE.search(text)
    if text_match:
        return f"HE {text_match.group(1)}/{text_match.group(2)} vp"
    return ""


def fi_transition_graph_corpus() -> CorpusStore:
    from lawvm.finland.corpus import _get_corpus_store

    return _get_corpus_store()


def fi_transition_graph_commencement_date(
    timelines: Mapping[LegalAddress, ProvisionTimeline],
) -> str:
    from lawvm.finland.fixed_term_expiry import _scan_statute_commencements

    commencements = _scan_statute_commencements(timelines)
    if len(commencements) == 1:
        return commencements[0]
    return ""


def finland_transition_graph_export_profile() -> TransitionGraphExportProfile:
    return TransitionGraphExportProfile(
        jurisdiction="fi",
        lang="fi",
        canonical_statute_id=canonical_statute_id,
        engine_statute_id=engine_statute_id,
        statute_url=fi_current_statute_url,
        amendment_url=fi_amendment_url,
        # The neutral profile hook is intentionally object-typed because it is
        # shared by jurisdictions with different corpus waists.  Finland's
        # implementation has a concrete owner; this named adapter cast keeps
        # that generic seam explicit instead of leaking ``object`` into the
        # jurisdiction phase boundary.
        source_reference=cast(SourceReferenceExtractor, extract_fi_source_reference),
        corpus=fi_transition_graph_corpus,
        commencement_date=cast(
            CommencementDateResolver,
            fi_transition_graph_commencement_date,
        ),
    )
