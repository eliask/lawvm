"""``lawvm show`` — pretty human-readable statute tree (FI frontend).

Surface contract: pretty-print the statute tree as a juridical reader
expects — ``1 luku Yleiset säännökset`` / ``5 § Soveltamisala`` /
``a) kohta``. Body and attachments render as one continuous tree (SDOC-13:
a projection must include attachments/schedules unless explicitly scoped
out via ``--no-attachments``).

OSC 8 terminal hyperlinks wrap ``Y/N`` statute-id tokens that appear in
the rendered text. The visible character cells are unchanged; the URL is
attached invisibly (§ SDOC — attachment-supplements render as part of the
same tree). Hyperlink emission is gated through :func:`should_hyperlink`
(``--hyperlinks auto|always|never``, default ``auto``).

This is the *pretty* counterpart to ``lawvm dump`` (technical IR labels:
CHAPTER/SECTION/CONTENT). Today they share the FI replay path through
``call_replay_xml``. The ``--format`` selector carries future html/json
projections without touching the printer surface.

Operating contract: AGENTS.md §2.10 projection plane (a projection is never
the source of truth; it must be re-derivable from a committed dossier).
"""
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Never, Protocol, cast

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.ir_helpers import irnode_to_text
from lawvm.core import tree_ops as _tops
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.timeline_results import (
    TimelineInfluenceActivation,
    TimelineInfluenceAccountClassification,
    TimelineInfluenceQuery,
    TimelineInfluenceQueryType,
    TimelineRequiredEffectInfluenceAccount,
    classify_timeline_required_effect_influence_account,
)
from lawvm.core.timeline_occurrence import bind_timeline_named_source_target
from lawvm.finland.ir_tree_dump import (
    format_ir_pretty,
    format_tombstone_record,
    format_unified_statute,
)
from lawvm.finland.replay_entrypoint import replay_xml
from lawvm.finland.replay_request import (
    ReplayXmlRequest,
    ReplayXmlSinks,
    call_replay_xml,
    dated_whole_work_replay_request,
)
from lawvm.finland.helpers import fi_label_norm
from lawvm.finland.statute import ReplayResult
from lawvm.finland.statute_id import engine_statute_id
from lawvm.tools.hyperlinks import (
    consolidated_url_from_id,
    hyperlink,
    should_hyperlink,
)

# ``Y/N`` statute-id tokens, e.g. ``578/1995`` — four-digit year minimum
# to avoid catching bare fractions. Routed through ``compile_classifier_regex``
# per AGENTS.md §2.4 (classifier patterns must go through the safety lint +
# sound required-literal prefilter, never raw ``re.compile``).
_STATUTE_TOKEN_RE = compile_classifier_regex(
    r"\b(\d{2,4}/\d{1,5})\b",
    classifier_id="lawvm.tools.show.statute_token",
)

_REPLAY_PRODUCTS_MODULE = "lawvm.finland.replay_products"
_FI_LABEL_NORMALIZER_NAME = "fi_label_norm_v1"


def _is_exact_replay_type(value: object, type_name: str) -> bool:
    value_type = type(value)
    return (
        value_type.__module__ == _REPLAY_PRODUCTS_MODULE
        and value_type.__qualname__ == type_name
    )


def _hyperlink_statute_tokens(text: str, *, enabled: bool) -> str:
    """Wrap Y/N statute-id tokens in OSC 8 hyperlinks (or pass through).

    ``enabled`` is the caller's :func:`should_hyperlink` decision — the
    function is the only place that emits an OSC sequence for statute ids
    in the rendered tree (single chokepoint, single policy).
    """
    if not enabled:
        return text

    def _wrap(m: "re.Match[str]") -> str:
        sid = m.group(1)
        url = consolidated_url_from_id(sid)
        if url is None:
            return sid
        return hyperlink(sid, url)

    return _STATUTE_TOKEN_RE.sub(_wrap, text)


def _render_text(
    body_ir: IRNode,
    att_supps: Sequence,
    *,
    max_text: int | None,
    include_attachments: bool,
    tombstones: Sequence = (),
) -> str:
    if include_attachments:
        # SDOC-13 unified projection — attachments render as APPENDIX
        # siblings of BODY under one HCONTAINER root (one walk). Tombstones
        # surface inline at their target address position in the body walk
        # (AGENTS.md §0 — over-repeal visibility).
        return format_unified_statute(
            body_ir,
            att_supps,
            max_text=max_text,
            max_table_rows=5,
            tombstones=tombstones,
        )
    return format_ir_pretty(
        body_ir,
        max_text=max_text,
        max_table_rows=5,
        tombstones=tombstones,
    )


def _refuse_show_subject(rule_id: str, detail: str) -> Never:
    print(f"ERROR: LAWVM_MATERIALIZATION_UNAVAILABLE: {rule_id}: {detail}", file=sys.stderr)
    raise SystemExit(2)


class _MaterializationSpecView(Protocol):
    """Read-only selector fields used by the influence-safety check."""

    as_of: str
    query_type: str
    label_normalizer: str | None
    pit_input_adjustment: str


def _require_influence_safe_show_subject(
    master: ReplayResult,
    *,
    statute_id: str,
    as_of: str,
    requested_path: tuple[tuple[str, str], ...] | None = None,
    printed_path: tuple[tuple[str, str], ...] | None = None,
) -> None:
    """Receive required-effect uncertainty for the exact value being printed.

    Inactive influence is not a checked source, legal state or complete query.
    This reader retains its existing value projection and delegates the
    time/scope relation to its canonical owner.
    """
    if type(master) is not ReplayResult:
        # LOCAL_CLI_COMPAT: old manually assembled read fixtures have no
        # products. A carried product is never interpreted through that shape.
        if getattr(master, "products", None) is None:
            return
        _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "replay result is not the typed product owner")
    products = master.products
    if not _is_exact_replay_type(products, "ReplayProducts"):
        _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "replay products are unavailable")
    account = products.required_effect_influence_account
    if account is None:
        return
    if type(account) is not TimelineRequiredEffectInfluenceAccount:
        _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "required-effect account is unavailable")
    spec = products.materialization_spec
    if not _is_exact_replay_type(spec, "MaterializationSpec"):
        _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "materialization selector is unavailable")
    selector = cast(_MaterializationSpecView, spec)
    if (type(selector.as_of) is not str
        or type(selector.query_type) is not str
        or selector.query_type not in {"governing", "in_force"}):
        _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "materialization selector is unavailable")
    work = engine_statute_id(master.id)
    if (engine_statute_id(statute_id) != work or account.affected_work_id != work
        or (as_of and as_of != selector.as_of)):
        _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "printed work or date differs from the retained materialization")
    query_type = (TimelineInfluenceQueryType.GOVERNING
                  if selector.query_type == "governing" else TimelineInfluenceQueryType.IN_FORCE)
    def classify(path: tuple[tuple[str, str], ...] | None) -> TimelineInfluenceAccountClassification:
        try:
            query = TimelineInfluenceQuery(
                affected_work_id=work, instant=selector.as_of,
                query_type=query_type, requested_path=path,
            )
        except (TypeError, ValueError) as exc:
            _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", f"invalid materialization selector: {exc}")
        return classify_timeline_required_effect_influence_account(account=account, query=query)

    # Time irrelevance applies to every locus, including unsupported address
    # transfers. It does not require rebuilding or normalizing the printed IR.
    if classify(None).activation is TimelineInfluenceActivation.INACTIVE:
        return
    if printed_path is not None:
        if (requested_path is None or products.timelines is None
            or type(selector.label_normalizer) is not str or selector.label_normalizer != _FI_LABEL_NORMALIZER_NAME
            or type(products.migration_events) is not tuple or products.migration_events
            or type(selector.pit_input_adjustment) is not str or selector.pit_input_adjustment != "none"
            or not _show_path_matches(printed_path, requested_path, label_key=fi_label_norm)):
            _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "scoped print path has no supported materialization binding")

        def normalize(address: LegalAddress) -> LegalAddress:
            return replace(address, path=tuple((kind, fi_label_norm(label)) for kind, label in address.path))

        try:
            binding = bind_timeline_named_source_target(
                LegalAddress(path=printed_path), owned_addresses=products.timelines,
                normalize=normalize,
            )
        except (TypeError, ValueError) as exc:
            _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", f"invalid scoped print binding: {exc}")
        if binding.bound_target is None:
            _refuse_show_subject("lawvm.show.required_effect_subject_unavailable", "scoped print path has no owned timeline locus")
        if classify(binding.bound_target.path).activation is TimelineInfluenceActivation.INACTIVE:
            return
    _refuse_show_subject(
        "timeline.required_effect_influence_active",
        f"required effect remains unresolved for {work} at {selector.as_of}",
    )


def main(args) -> None:
    """``lawvm show`` entry point.

    Reuses the FI replay path (the same one ``dump`` uses) so the rendered
    tree is the same materialised PIT the rest of the pipeline produces.
    """
    sid = args.statute_id
    as_of = getattr(args, "as_of", "") or ""
    address = getattr(args, "address", "") or ""
    max_text_raw = getattr(args, "max_text", None)
    max_text = int(max_text_raw) if max_text_raw is not None else None
    include_attachments = not getattr(args, "no_attachments", False)
    use_json = bool(getattr(args, "json", False))

    hyperlinks_mode = getattr(args, "hyperlinks", "auto") or "auto"
    link_enabled = should_hyperlink(hyperlinks_mode, sys.stdout, is_json=use_json)

    replay_meta: dict[str, object] = {}
    master = call_replay_xml(
        replay_xml,
        request=(
            dated_whole_work_replay_request(parent_id=sid, as_of=as_of)
            if as_of and not address
            else ReplayXmlRequest(parent_id=sid, mode="legal_pit", as_of=as_of, quiet=True)
        ),
        sinks=ReplayXmlSinks(replay_meta_out=replay_meta),
    )

    if master is None or master.ir is None:
        print(f"No replay result for {sid}", file=sys.stderr)
        sys.exit(1)

    body_ir = master.ir
    att_supps = tuple(getattr(getattr(master, "ctx", None), "attachment_supplements", ()))
    products = getattr(master, "products", None)
    tombstones = tuple(getattr(products, "tombstones", ()) or ())

    if address:
        # Scoped view: resolve the address against the materialised tree
        # and print just that subtree's pretty form.
        addr = _parse_address(address)
        if addr is None:
            print(f"ERROR: unrecognised address {address!r}", file=sys.stderr)
            sys.exit(2)
        path = _find_show_address(body_ir, addr)
        if not path:
            matching_tombstones = tuple(
                tomb
                for tomb in tombstones
                if tomb.address.path == tuple(addr)
            )
            if matching_tombstones:
                _require_influence_safe_show_subject(
                    master,
                    statute_id=sid,
                    as_of=as_of,
                    requested_path=tuple(addr),
                    printed_path=tuple(addr),
                )
                if use_json:
                    import json as _json

                    print(_json.dumps(
                        {
                            "statute_id": sid,
                            "as_of": as_of,
                            "address": address,
                            "tombstones": [
                                {
                                    "kind": tomb.kind,
                                    "label": tomb.label,
                                    "source_statute": tomb.source_statute,
                                    "effective": tomb.effective,
                                    "enacted": tomb.enacted,
                                    "variant_kind": tomb.variant_kind,
                                    "op_id": tomb.op_id,
                                    "disposition": tomb.disposition,
                                }
                                for tomb in matching_tombstones
                            ],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ))
                else:
                    print(f"Statute: {sid}  Address: {address}")
                    for tomb in matching_tombstones:
                        print(
                            _hyperlink_statute_tokens(
                                format_tombstone_record(tomb),
                                enabled=link_enabled,
                            )
                        )
                return
            print(f"(provision {address} not found in replay output)", file=sys.stderr)
            sys.exit(1)
        node = _tops.resolve(body_ir, path)
        if node is None:
            print(f"(provision {address} not resolvable in replay output)", file=sys.stderr)
            sys.exit(1)
        _require_influence_safe_show_subject(
            master, statute_id=sid, as_of=as_of,
            requested_path=tuple(addr), printed_path=tuple(path),
        )
        if use_json:
            import json as _json

            print(_json.dumps(
                {"statute_id": sid, "as_of": as_of, "address": address, "text": irnode_to_text(node)},
                ensure_ascii=False,
                indent=2,
            ))
        else:
            print(f"Statute: {sid}  Address: {address}")
            render = format_ir_pretty(node, max_text=max_text, max_table_rows=5)
            print(_hyperlink_statute_tokens(render, enabled=link_enabled))
        return

    _require_influence_safe_show_subject(master, statute_id=sid, as_of=as_of)
    if use_json:
        import json as _json

        from lawvm.finland.ir_serialize import ir_to_json

        doc: dict[str, object] = {
            "statute_id": sid,
            "as_of": as_of,
            "title": getattr(master, "title", ""),
            "body": ir_to_json(body_ir),
        }
        if include_attachments and att_supps:
            doc["attachments"] = [
                {"pdf_name": getattr(s, "pdf_name", ""), "pdf_text_length": getattr(s, "pdf_text_length", 0), "ir": ir_to_json(s.ir)}
                for s in att_supps
            ]
        print(_json.dumps(doc, ensure_ascii=False, indent=2))
        return

    # Default: pretty human-readable with OSC 8 on Y/N statute-id tokens.
    print(f"Statute: {sid}")
    if as_of:
        print(f"As-of  : {as_of}")
    if att_supps and include_attachments:
        print(f"Attachments: {len(att_supps)}")
    print()
    render = _render_text(
        body_ir,
        att_supps,
        max_text=max_text,
        include_attachments=include_attachments,
        tombstones=tombstones,
    )
    print(_hyperlink_statute_tokens(render, enabled=link_enabled))


# ---------------------------------------------------------------------------
# Address parsing — local copy of dump's contract (avoid coupling to dump's
# internal helper exports; the parse is intentionally tiny and string-based
# — no regex required for "kind:label" / "kind:label/kind:label" shapes).
# ---------------------------------------------------------------------------

_ADDR_KINDS = frozenset(
    ("chapter", "section", "subsection", "paragraph", "item", "part", "appendix", "schedule")
)


def _parse_address(addr: str) -> list[tuple[str, str]] | None:
    """Parse ``kind:label`` / ``kind:label/kind:label`` addresses.

    Every segment is kept. ``chapter:1/section:5`` is that chapter's
    section 5, not the first section 5.
    """
    if not addr or not addr.strip():
        return None
    parts: list[tuple[str, str]] = []
    for segment in addr.split("/"):
        piece = segment.strip()
        if ":" not in piece:
            return None
        kind, _, label = piece.partition(":")
        kind = kind.strip()
        label = label.strip()
        if kind not in _ADDR_KINDS or not label:
            return None
        parts.append((kind, label))
    return parts or None


def _show_path_matches(
    path: tuple[tuple[str, str], ...],
    parts: Sequence[tuple[str, str]],
    *,
    label_key: Callable[[str], str],
) -> bool:
    """One observing match law for the selected path and its declared policy."""
    cursor = 0
    for kind, label in parts:
        wanted = label_key(label)
        found = False
        while cursor < len(path):
            step_kind, step_label = path[cursor]
            cursor += 1
            if step_kind == kind and label_key(step_label) == wanted:
                found = True
                break
        if not found:
            return False
    return True


def _find_show_address(tree: IRNode, parts: list[tuple[str, str]]):
    """Return the first IR path whose steps cover the address.

    ``section:5`` stays the first section 5. ``chapter:1/section:5`` keeps
    that chapter's section 5. Section 50 is a different label.
    """
    leaf_kind, leaf_label = parts[-1]
    for path in _tops.find_all(tree, leaf_kind, leaf_label):
        if _show_path_matches(path, parts, label_key=_tops.normalized_label_key):
            return path
    return None


__all__ = ["main"]
