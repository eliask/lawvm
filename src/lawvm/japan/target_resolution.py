"""Scoped, ambiguity-preserving target resolution for Japanese quote clauses."""

from dataclasses import dataclass, replace

from lawvm.core.ir import IRNode, IRStatute, LegalAddress
from lawvm.core.stage_result import CoverageCertificate, Residual, StageResult
from lawvm.core import tree_ops
from lawvm.core.semantic_types import IRNodeKind
from lawvm.japan.amendment_ast import (
    JPAmendmentClause,
    JPMovePayload,
    JPStructuralReference,
    JPSupplementaryRootCompoundPayload,
)

@dataclass(frozen=True, slots=True)
class JPTargetCandidate:
    target_path: tuple[tuple[str, str], ...]
    text_path: tuple[tuple[str, str], ...] | None
    occurrence_count: int
    root: str | None = None
    matched_text: str | None = None
    match_rule_id: str | None = None


@dataclass(frozen=True, slots=True)
class _JPTextMatch:
    """One typed source-to-IR quote match, including any presentation rule."""

    text_path: tuple[tuple[str, str], ...]
    occurrence_count: int
    matched_text: str
    match_rule_id: str | None = None


_JP_RUBY_PARENTHETICAL_SURFACE_RULE_ID = (
    "japan.quote_target.ruby_parenthetical_surface.v1"
)
_JP_DASH_SURFACE_RULE_ID = "japan.quote_target.dash_surface.v1"
_JP_DASH_SURFACE_CHARS = "－—–―-"
_JP_DASH_SURFACE_CANONICAL = "－"


@dataclass(frozen=True, slots=True)
class JPSupplementaryRootCompoundTarget:
    """Exact structural slots owned by a supplementary-root compound clause.

    e-Gov's merged XML represents the current ``SupplProvision`` as the one
    root without an ``AmendLawNum`` attribute; historical amendment snapshots
    carry that attribute.  The selector is evidence from the typed XML
    lowering, not a positional preference.  Each address remains explicit so
    replay can honour duplicate-root ordinals instead of silently choosing the
    first matching appendix.
    """

    root_address: LegalAddress
    paragraph_address: LegalAddress
    number_address: LegalAddress
    heading_address: LegalAddress
    inserted_paragraph_address: LegalAddress
    rule_id: str = "japan.target.supplementary_current_root_unique_unamended.v1"

    def __post_init__(self) -> None:
        addresses = (
            self.root_address,
            self.paragraph_address,
            self.number_address,
            self.heading_address,
            self.inserted_paragraph_address,
        )
        if any(type(address) is not LegalAddress for address in addresses):
            raise TypeError("compound target addresses must be LegalAddress")
        if any(address.root != "supplements" for address in addresses):
            raise ValueError("compound target addresses must name supplements")
        if self.root_address.path != self.root_address.path[:1]:
            raise ValueError("compound root address must name exactly one root node")
        if self.paragraph_address.path[:-1] != self.root_address.path:
            raise ValueError("compound paragraph must be a direct root child")
        if self.number_address.path[:-1] != self.paragraph_address.path:
            raise ValueError("compound number must be a direct paragraph child")
        if self.heading_address.path[:-1] != self.paragraph_address.path:
            raise ValueError("compound heading must be a direct paragraph child")
        if self.inserted_paragraph_address.path[:-1] != self.root_address.path:
            raise ValueError("compound insertion must be a direct root child")
        if type(self.rule_id) is not str or not self.rule_id.strip():
            raise ValueError("compound target rule_id must be non-empty")
        if self.rule_id != "japan.target.supplementary_current_root_unique_unamended.v1":
            raise ValueError("compound target rule_id is not caller-selectable")


@dataclass(frozen=True, slots=True)
class _JPTargetScope:
    node: IRNode
    root: str | None
    residuals: tuple[Residual, ...] = ()


@dataclass(frozen=True, slots=True)
class JPQuoteResolution:
    clause_id: str
    status: str
    target_address: LegalAddress | None
    text_path: tuple[tuple[str, str], ...] | None
    old_text: str
    occurrence_count: int
    candidates: tuple[JPTargetCandidate, ...]
    destination_address: LegalAddress | None = None
    destination_candidates: tuple[LegalAddress, ...] = ()
    reason: str = ""
    compound_target: JPSupplementaryRootCompoundTarget | None = None
    scope_rule_id: str = "japan.quote_target.direct.v1"
    matched_text: str | None = None
    match_rule_id: str | None = None


def resolve_japanese_quote_target(
    statute: IRStatute,
    clause: JPAmendmentClause,
    *,
    expected_target_law_number: str | None = None,
    _surface_cache: dict[int, str] | None = None,
) -> StageResult[JPQuoteResolution]:
    """Resolve a clause's explicit structural scope and prove one old quote."""

    if type(statute) is not IRStatute:
        raise TypeError("statute must be exactly IRStatute")
    target_scope = _target_scope(statute, clause.target_path, clause)
    target_paths, scope_rule_id, scope_residuals = _quote_target_paths(
        target_scope.node,
        clause,
    )
    target_paths = (
        ()
        if target_scope.residuals or scope_residuals
        else target_paths
    )
    candidates: list[JPTargetCandidate] = []
    for target_path in target_paths:
        target_node = tree_ops.resolve(target_scope.node, target_path)
        if target_node is None:
            continue
        text_matches = _leaf_text_matches(
            target_node,
            target_path,
            clause.old_text.text,
            surface_cache=_surface_cache,
        )
        if text_matches:
            for text_match in text_matches:
                candidates.append(
                    JPTargetCandidate(
                        target_path=target_path,
                        text_path=text_match.text_path,
                        occurrence_count=text_match.occurrence_count,
                        root=target_scope.root,
                        matched_text=text_match.matched_text,
                        match_rule_id=text_match.match_rule_id,
                    )
                )
        else:
            candidates.append(
                JPTargetCandidate(
                    target_path=target_path,
                    text_path=None,
                    occurrence_count=0,
                    root=target_scope.root,
                )
            )

    matched = tuple(candidate for candidate in candidates if candidate.text_path is not None)
    residuals = list(
        _target_work_binding_residuals(clause, expected_target_law_number)
    )
    residuals.extend(target_scope.residuals)
    residuals.extend(scope_residuals)
    all_unique = bool(matched) and all(
        candidate.occurrence_count == 1 for candidate in matched
    )
    multi_scope = scope_rule_id != "japan.quote_target.direct.v1"
    complete_scope = len(matched) == len(target_paths) if multi_scope else len(matched) == 1
    if all_unique and complete_scope and not scope_residuals:
        candidate = matched[0]
        return StageResult(
            value=JPQuoteResolution(
                clause_id=clause.clause_id,
                status="resolved" if len(matched) == 1 else "resolved_group",
                target_address=(
                    LegalAddress(
                        path=candidate.text_path or (), root=target_scope.root
                    )
                    if len(matched) == 1
                    else None
                ),
                text_path=candidate.text_path if len(matched) == 1 else None,
                old_text=clause.old_text.text,
                occurrence_count=sum(
                    item.occurrence_count for item in matched
                ),
                candidates=tuple(candidates),
                scope_rule_id=scope_rule_id,
                matched_text=(
                    candidate.matched_text
                    if len(matched) == 1
                    else None
                ),
                match_rule_id=(
                    candidate.match_rule_id
                    if len(matched) == 1
                    else None
                ),
            ),
            coverage=CoverageCertificate(
                unit="japan_quote_target_candidates",
                total=len(candidates) + len(residuals),
                owned=len(matched),
                residual=max(0, len(candidates) - len(matched)) + len(residuals),
                totality_claimed=True,
            ),
            residuals=tuple(residuals),
        )

    if target_scope.residuals:
        status = "unresolved"
        reason = "the declared supplementary/body root is not safely resolved"
        kind = "japan_quote_target_root_unresolved"
    elif multi_scope and matched and len(matched) != len(target_paths):
        status = "not_found"
        reason = (
            "a typed multi-target quote scope contains at least one target "
            "without exactly one occurrence of the old wording"
        )
        kind = "japan_quote_target_scope_incomplete"
    elif not matched:
        status = "not_found"
        reason = "quoted old wording has no occurrence in the declared target scope"
        kind = "japan_quote_target_precondition_missing"
    elif any(candidate.occurrence_count != 1 for candidate in matched):
        status = "ambiguous"
        reason = "quoted old wording occurs zero or multiple times in candidate target nodes"
        kind = "japan_quote_target_occurrence_ambiguous"
    else:
        status = "ambiguous"
        reason = "more than one scoped target node contains the quoted old wording"
        kind = "japan_quote_target_scope_ambiguous"
    residuals.append(
        Residual(
            kind=kind,
            reason=reason,
            scope=clause.clause_id,
            source_unit_id=clause.source_unit_id,
            char_start=clause.source_span.char_start,
            char_end=clause.source_span.char_end,
            text=clause.surface_text,
            blocking=True,
        )
    )
    return StageResult(
        value=JPQuoteResolution(
            clause_id=clause.clause_id,
            status=status,
            target_address=None,
            text_path=None,
            old_text=clause.old_text.text,
            occurrence_count=sum(item.occurrence_count for item in matched),
            candidates=tuple(candidates),
            reason=reason,
            scope_rule_id=scope_rule_id,
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_quote_target_candidates",
            total=len(candidates) + len(residuals),
            owned=0,
            residual=len(candidates) + len(residuals),
            violation=0,
            totality_claimed=True,
        ),
    )


def resolve_japanese_structural_target(
    statute: IRStatute,
    clause: JPAmendmentClause,
    *,
    expected_target_law_number: str | None = None,
) -> StageResult[JPQuoteResolution]:
    """Resolve one explicit structural target for non-quote families.

    Structural actions do not use text occurrence as authority.  They still
    require exactly one existing target in the declared scope; insertion
    payloads may name an anchor separately, but never broaden this candidate
    set implicitly.
    """
    if type(statute) is not IRStatute:
        raise TypeError("statute must be exactly IRStatute")
    if clause.action == "supplementary_root_compound" and isinstance(
        clause.payload, JPSupplementaryRootCompoundPayload
    ):
        return _resolve_supplementary_root_compound_target(
            statute,
            clause,
            expected_target_law_number=expected_target_law_number,
        )
    target_scope = _target_scope(statute, clause.target_path, clause)
    paths = (
        ()
        if target_scope.residuals
        else _candidate_paths(target_scope.node, clause.target_path)
    )
    candidates = tuple(
        JPTargetCandidate(
            target_path=path,
            text_path=path,
            occurrence_count=0,
            root=target_scope.root,
        )
        for path in paths
        if tree_ops.resolve(target_scope.node, path) is not None
    )
    work_residuals = list(
        _target_work_binding_residuals(clause, expected_target_law_number)
    )
    work_residuals.extend(target_scope.residuals)
    destination_candidates: tuple[LegalAddress, ...] = ()
    destination_residual: Residual | None = None
    destination_scope = _JPTargetScope(node=statute.body, root=None)
    if clause.action == "move" and isinstance(clause.payload, JPMovePayload):
        destination_scope = _target_scope(statute, clause.payload.to_path, clause)
        destination_paths = (
            ()
            if destination_scope.residuals
            else _candidate_paths(destination_scope.node, clause.payload.to_path)
        )
        destination_candidates = tuple(
            LegalAddress(path=path, root=destination_scope.root)
            for path in destination_paths
            if tree_ops.resolve(destination_scope.node, path) is not None
        )
        work_residuals.extend(destination_scope.residuals)
        if len(destination_candidates) != 1:
            destination_residual = Residual(
                kind=(
                    "japan_move_destination_missing"
                    if not destination_candidates
                    else "japan_move_destination_ambiguous"
                ),
                reason=(
                    "move destination parent is absent"
                    if not destination_candidates
                    else "move destination parent resolves to multiple nodes"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                char_start=clause.source_span.char_start,
                char_end=clause.source_span.char_end,
                text=clause.surface_text,
                blocking=True,
            )

    destination_scope_residuals = destination_scope.residuals
    if (
        len(candidates) == 1
        and destination_residual is None
        and not target_scope.residuals
        and not destination_scope_residuals
    ):
        target = candidates[0].target_path
        return StageResult(
            value=JPQuoteResolution(
                clause_id=clause.clause_id,
                status="resolved",
                target_address=LegalAddress(path=target, root=target_scope.root),
                text_path=target,
                old_text="",
                occurrence_count=0,
                candidates=candidates,
                destination_address=(
                    destination_candidates[0]
                    if destination_candidates
                    else None
                ),
                destination_candidates=destination_candidates,
            ),
            coverage=CoverageCertificate(
                unit="japan_structural_target_candidates",
                total=len(candidates) + len(destination_candidates) + len(work_residuals),
                owned=1,
                residual=max(
                    0, len(work_residuals) + len(destination_candidates) - 1
                ),
                totality_claimed=True,
            ),
            residuals=tuple(work_residuals),
        )
    reason = (
        "structural target is absent"
        if not candidates
        else (
            "move destination parent is not uniquely resolved"
            if destination_residual is not None
            else "structural target resolves to multiple candidate nodes"
        )
    )
    residual = Residual(
        kind=(
            "japan_structural_target_missing"
            if not candidates
            else "japan_structural_target_ambiguous"
        ),
        reason=reason,
        scope=clause.clause_id,
        source_unit_id=clause.source_unit_id,
        char_start=clause.source_span.char_start,
        char_end=clause.source_span.char_end,
        text=clause.surface_text,
        blocking=True,
    )
    residuals = (
        *work_residuals,
        residual,
        *((destination_residual,) if destination_residual is not None else ()),
    )
    return StageResult(
        value=JPQuoteResolution(
            clause_id=clause.clause_id,
            status="not_found" if not candidates else "ambiguous",
            target_address=None,
            text_path=None,
            old_text="",
            occurrence_count=0,
            candidates=candidates,
            destination_candidates=destination_candidates,
            reason=reason,
        ),
        residuals=residuals,
        coverage=CoverageCertificate(
            unit="japan_structural_target_candidates",
            total=len(candidates) + len(destination_candidates) + len(residuals),
            owned=0,
            residual=max(1, len(candidates)) + len(work_residuals),
            totality_claimed=True,
        ),
    )


def _resolve_supplementary_root_compound_target(
    statute: IRStatute,
    clause: JPAmendmentClause,
    *,
    expected_target_law_number: str | None,
) -> StageResult[JPQuoteResolution]:
    """Resolve the three direct slots of the compound supplementary edit.

    The source says ``附則`` rather than naming an amendment-history root.  In
    the e-Gov merged XML the current root is identified by the *absence* of
    ``AmendLawNum``; every historical root is explicitly marked.  We admit the
    compound only when that typed source attribute yields one root and all
    three required preconditions (empty paragraph number, absent heading,
    vacant paragraph 2) are proven in that root.
    """

    payload = clause.payload
    if not isinstance(payload, JPSupplementaryRootCompoundPayload):
        raise TypeError("compound target resolver requires its typed payload")
    residuals = list(_target_work_binding_residuals(clause, expected_target_law_number))
    supplements = tuple(statute.supplements)
    candidates: list[JPTargetCandidate] = []
    unamended: list[tuple[int, IRNode, int]] = []
    malformed_roots: list[int] = []
    for index, node in enumerate(supplements):
        if node.kind is not IRNodeKind.APPENDIX:
            continue
        label = node.label or ""
        sibling_ordinal = 1 + sum(
            1
            for prior in supplements[:index]
            if prior.kind is IRNodeKind.APPENDIX and (prior.label or "") == label
        )
        candidates.append(
            JPTargetCandidate(
                target_path=(("appendix", label),),
                text_path=None,
                occurrence_count=0,
                root="supplements",
            )
        )
        attributes = _jp_source_attributes(node)
        if attributes is None:
            malformed_roots.append(index)
            continue
        if not any(key == "AmendLawNum" for key, _value in attributes):
            unamended.append((index, node, sibling_ordinal))

    if malformed_roots:
        residuals.append(
            Residual(
                kind="japan_compound_root_source_attributes_unresolved",
                reason=(
                    "one or more supplementary roots have malformed typed XML "
                    "source attributes; current-root identity is not admissible"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                char_start=clause.source_span.char_start,
                char_end=clause.source_span.char_end,
                text=clause.surface_text,
                blocking=True,
            )
        )
    if len(unamended) != 1:
        residuals.append(
            Residual(
                kind=(
                    "japan_compound_current_root_missing"
                    if not unamended
                    else "japan_compound_current_root_ambiguous"
                ),
                reason=(
                    "the typed XML source attributes do not identify exactly one "
                    "unamended current supplementary root"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                char_start=clause.source_span.char_start,
                char_end=clause.source_span.char_end,
                text=clause.surface_text,
                blocking=True,
            )
        )
    if residuals:
        return StageResult(
            value=JPQuoteResolution(
                clause_id=clause.clause_id,
                status="unresolved",
                target_address=None,
                text_path=None,
                old_text="",
                occurrence_count=0,
                candidates=tuple(candidates),
                reason="supplementary current-root identity is not admitted",
            ),
            residuals=tuple(residuals),
            coverage=CoverageCertificate(
                unit="japan_supplementary_compound_target_slots",
                total=max(1, len(candidates)) + len(residuals),
                owned=0,
                residual=max(1, len(candidates)) + len(residuals),
                totality_claimed=True,
            ),
        )

    _root_index, root_node, root_ordinal = unamended[0]
    root_path = (("appendix", root_node.label or ""),)
    root_address = LegalAddress(
        path=root_path,
        ordinals=((0, root_ordinal),),
        root="supplements",
    )
    paragraphs = tuple(
        (index, child)
        for index, child in enumerate(root_node.children)
        if child.kind is IRNodeKind.SUBSECTION and (child.label or "") == "1"
    )
    if len(paragraphs) != 1:
        residuals.append(
            _compound_precondition_residual(
                clause,
                "japan_compound_first_paragraph_unresolved",
                "the current supplementary root must contain exactly one direct paragraph 1",
            )
        )
    else:
        _paragraph_index, paragraph = paragraphs[0]
        paragraph_path = root_path + (("subsection", "1"),)
        paragraph_address = LegalAddress(
            path=paragraph_path,
            ordinals=((0, root_ordinal),),
            root="supplements",
        )
        numbers = tuple(
            child
            for child in paragraph.children
            if child.kind is IRNodeKind.NUM and (child.label or "") == ""
        )
        headings = tuple(child for child in paragraph.children if child.kind is IRNodeKind.HEADING)
        second_paragraphs = tuple(
            child
            for child in root_node.children
            if child.kind is IRNodeKind.SUBSECTION and (child.label or "") == "2"
        )
        if len(numbers) != 1:
            residuals.append(
                _compound_precondition_residual(
                    clause,
                    "japan_compound_first_number_unresolved",
                    "the first supplementary paragraph must expose exactly one number node",
                )
            )
        elif numbers[0].text:
            residuals.append(
                _compound_precondition_residual(
                    clause,
                    "japan_compound_first_number_already_present",
                    "the first supplementary paragraph number is already displayed; source precondition is absent",
                )
            )
        if headings:
            residuals.append(
                _compound_precondition_residual(
                    clause,
                    "japan_compound_heading_destination_occupied",
                    "the first supplementary paragraph already has a heading",
                )
            )
        if second_paragraphs:
            residuals.append(
                _compound_precondition_residual(
                    clause,
                    "japan_compound_insert_destination_occupied",
                    "supplementary paragraph 2 already exists",
                )
            )
        if not residuals:
            target = JPSupplementaryRootCompoundTarget(
                root_address=root_address,
                paragraph_address=paragraph_address,
                number_address=LegalAddress(
                    path=paragraph_path + (("num", ""),),
                    ordinals=((0, root_ordinal),),
                    root="supplements",
                ),
                heading_address=LegalAddress(
                    path=paragraph_path + (("heading", ""),),
                    ordinals=((0, root_ordinal),),
                    root="supplements",
                ),
                inserted_paragraph_address=LegalAddress(
                    path=root_path + (("subsection", "2"),),
                    ordinals=((0, root_ordinal),),
                    root="supplements",
                ),
            )
            candidates = [
                JPTargetCandidate(
                    target_path=root_path,
                    text_path=paragraph_path,
                    occurrence_count=1,
                    root="supplements",
                )
            ]
            return StageResult(
                value=JPQuoteResolution(
                    clause_id=clause.clause_id,
                    status="resolved",
                    target_address=paragraph_address,
                    text_path=paragraph_path,
                    old_text="",
                    occurrence_count=1,
                    candidates=tuple(candidates),
                    compound_target=target,
                ),
                residuals=(),
                coverage=CoverageCertificate(
                    unit="japan_supplementary_compound_target_slots",
                    total=1,
                    owned=1,
                    residual=0,
                    totality_claimed=True,
                ),
            )
    return StageResult(
        value=JPQuoteResolution(
            clause_id=clause.clause_id,
            status="unresolved",
            target_address=None,
            text_path=None,
            old_text="",
            occurrence_count=0,
            candidates=tuple(candidates),
            reason="supplementary compound preconditions are not satisfied",
        ),
        residuals=tuple(residuals),
        coverage=CoverageCertificate(
            unit="japan_supplementary_compound_target_slots",
            total=1 + len(residuals),
            owned=0,
            residual=1 + len(residuals),
            totality_claimed=True,
        ),
    )


def _jp_source_attributes(
    node: IRNode,
) -> tuple[tuple[str, str], ...] | None:
    """Read the observed XML attribute carrier without guessing its shape."""

    raw = node.attrs.get("jp_source_attributes")
    if raw is None:
        return ()
    if type(raw) is not tuple:
        return None
    values: list[tuple[str, str]] = []
    for item in raw:
        if type(item) is not tuple or len(item) != 2:
            return None
        key, value = item
        if type(key) is not str or type(value) is not str:
            return None
        values.append((key, value))
    return tuple(values)


def _compound_precondition_residual(
    clause: JPAmendmentClause,
    kind: str,
    reason: str,
) -> Residual:
    return Residual(
        kind=kind,
        reason=reason,
        scope=clause.clause_id,
        source_unit_id=clause.source_unit_id,
        char_start=clause.source_span.char_start,
        char_end=clause.source_span.char_end,
        text=clause.surface_text,
        blocking=True,
    )


def _target_work_binding_residuals(
    clause: JPAmendmentClause, expected_target_law_number: str | None
) -> tuple[Residual, ...]:
    """Validate cross-artifact target-work identity before target admission."""
    if expected_target_law_number is None:
        return ()
    expected = _normalize_law_number(expected_target_law_number)
    if not expected:
        raise ValueError("expected_target_law_number must be non-empty when supplied")
    if clause.target_work is None:
        return (
            Residual(
                kind="japan_target_work_reference_missing",
                reason=(
                    "the source clause does not carry a target-work reference "
                    "for the declared cross-artifact identity check"
                ),
                scope=clause.clause_id,
                source_unit_id=clause.source_unit_id,
                char_start=clause.source_span.char_start,
                char_end=clause.source_span.char_end,
                text=clause.surface_text,
                blocking=True,
            ),
        )
    observed = _normalize_law_number(clause.target_work.law_number)
    if observed == expected:
        return ()
    return (
        Residual(
            kind="japan_target_work_identity_mismatch",
            reason=(
                "the House/XML target-work reference does not match the "
                f"declared checkpoint work {expected_target_law_number!r}"
            ),
            scope=clause.clause_id,
            source_unit_id=clause.target_work.span.unit_id,
            char_start=clause.target_work.span.char_start,
            char_end=clause.target_work.span.char_end,
            text=clause.target_work.text,
            blocking=True,
        ),
    )


def _normalize_law_number(value: str) -> str:
    return "".join(value.split()).replace("　", "")


def _target_scope(
    statute: IRStatute,
    refs: tuple[JPStructuralReference, ...],
    clause: JPAmendmentClause,
) -> _JPTargetScope:
    """Select the explicitly named address compartment for one reference set.

    The parser marks direct ``附則第...`` references as ``supplements``.  A
    mixed or unresolved marker is never treated as an ordinary body path:
    target resolution returns a blocking residual and an empty scope instead.
    """

    roots = tuple(dict.fromkeys(reference.root for reference in refs))
    if "unresolved" in roots:
        return _JPTargetScope(
            node=IRNode(kind=IRNodeKind.HCONTAINER),
            root=None,
            residuals=(
                Residual(
                    kind="japan_structural_root_unresolved",
                    reason=(
                        "the source names 附則 but its structural reference is not "
                        "in the direct supplementary-root form owned by the parser"
                    ),
                    scope=clause.clause_id,
                    source_unit_id=clause.source_unit_id,
                    char_start=clause.source_span.char_start,
                    char_end=clause.source_span.char_end,
                    text=clause.surface_text,
                    blocking=True,
                ),
            ),
        )
    if len(roots) > 1:
        return _JPTargetScope(
            node=IRNode(kind=IRNodeKind.HCONTAINER),
            root=None,
            residuals=(
                Residual(
                    kind="japan_structural_root_mixed",
                    reason=(
                        "one source clause mixes body and supplementary structural "
                        "roots; no single address compartment can be selected"
                    ),
                    scope=clause.clause_id,
                    source_unit_id=clause.source_unit_id,
                    char_start=clause.source_span.char_start,
                    char_end=clause.source_span.char_end,
                    text=clause.surface_text,
                    blocking=True,
                ),
            ),
        )
    root = roots[0] if roots else None
    if root == "supplements":
        return _JPTargetScope(
            node=IRNode(kind=IRNodeKind.HCONTAINER, children=statute.supplements),
            root=root,
        )
    return _JPTargetScope(node=statute.body, root=None)


def _candidate_paths(
    body: IRNode,
    refs: tuple[JPStructuralReference, ...],
) -> tuple[tuple[tuple[str, str], ...], ...]:
    """Resolve one independently declared structural reference path."""
    if not refs:
        return ()
    paths: tuple[tuple[tuple[str, str], ...], ...] = ((),)
    for reference in refs:
        kind = {
            "part": "part",
            "chapter": "chapter",
            "division": "division",
            "subdivision": "subdivision",
            "subdivision_item": "hcontainer",
            "appendix_table": "table",
            "appendix_figure": "appendix",
            "appendix_document": "appendix",
            "article": "section",
            "paragraph": "subsection",
            "item": "item",
        }.get(reference.level)
        if kind is None:
            return ()
        next_paths: list[tuple[tuple[str, str], ...]] = []
        for prefix in paths:
            scope = tree_ops.resolve(body, prefix)
            if scope is None:
                continue
            for relative in tree_ops.find_all(scope, kind, reference.label):
                next_paths.append(prefix + tuple(relative))
        paths = tuple(dict.fromkeys(next_paths))
    return paths


_JAPAN_REFERENCE_LEVEL_ORDER = {
    "part": 0,
    "chapter": 1,
    "division": 2,
    "subdivision": 3,
    "subdivision_item": 4,
    "article": 5,
    "paragraph": 6,
    "item": 7,
    # Appendix references are terminal structural targets in the Japanese
    # source grammar.  They still participate in the same-level conjunction
    # grammar (for example ``別表第二及び別表第四``), so give each appendix
    # form one shared terminal rank rather than treating it as an unknown
    # level and emitting a shape residual.
    "appendix_table": 8,
    "appendix_figure": 8,
    "appendix_document": 8,
}


def _is_direct_reference_chain(
    refs: tuple[JPStructuralReference, ...],
) -> bool:
    """Recognize one typed parent-to-descendant reference path.

    A clause can contain punctuation from earlier sibling actions before the
    final quote target (for example ``第X条...、同条第三項中``).  Surface
    punctuation alone must not reclassify the typed ``article → paragraph``
    chain as a conjunction.  Equal-level references remain eligible for the
    explicit range/conjunction grammar; this predicate only admits a strictly
    descending structural path under one source root.
    """

    if len(refs) < 2 or len({reference.root for reference in refs}) != 1:
        return False
    levels: list[int] = []
    for reference in refs:
        level = _JAPAN_REFERENCE_LEVEL_ORDER.get(reference.level)
        if level is None:
            return False
        levels.append(level)
    return all(left < right for left, right in zip(levels, levels[1:], strict=False))


_JAPAN_TARGET_CONJUNCTION_TOKENS = (
    "及び",
    "並びに",
    "又は",
    "、",
    "，",
    "・",
    ",",
)

# House drafting uses both the prose ``から…まで`` form and a full-width
# dash in compact ranges such as ``第三十一条－第三十三条``.  The dash is
# admitted only from the typed connector span between two structural
# references; it is never searched in the old quote or used to infer a
# target from rendered text.
_JAPAN_TARGET_RANGE_DASHES = ("－", "—", "–", "―", "-")


def _conjunction_reference_groups(
    refs: tuple[JPStructuralReference, ...],
    between: tuple[str, ...],
) -> tuple[tuple[JPStructuralReference, ...], ...] | None:
    """Partition typed references at explicit conjunction boundaries.

    The source grammar permits both ``第X条第一項及び第Y条`` (two paths)
    and ``第X条第三項及び第四項`` (one parent plus sibling children).  The
    parser's stable reference carrier is intentionally flat, so this helper
    reconstructs only those two bounded shapes from typed level order and the
    connector span between adjacent references.  A mixed sequence without an
    explicit connector remains unresolved.
    """

    if not refs or len(refs) != len(between) + 1:
        return None
    if len({reference.root for reference in refs}) != 1:
        return None
    groups: list[tuple[JPStructuralReference, ...]] = []
    current: list[JPStructuralReference] = [refs[0]]
    for index, reference in enumerate(refs[1:]):
        previous = current[-1]
        previous_level = _JAPAN_REFERENCE_LEVEL_ORDER.get(previous.level)
        current_level = _JAPAN_REFERENCE_LEVEL_ORDER.get(reference.level)
        if previous_level is None or current_level is None:
            return None
        if current_level > previous_level:
            current.append(reference)
            continue
        fragment = between[index]
        if not any(token in fragment for token in _JAPAN_TARGET_CONJUNCTION_TOKENS):
            return None
        groups.append(tuple(current))
        # Equal-level children inherit the already typed parent path.  A
        # lower-level reference starts a new independently declared target.
        if current_level == previous_level and len(current) > 1:
            current = [*current[:-1], reference]
        else:
            current = [reference]
    groups.append(tuple(current))
    return tuple(groups)


def _quote_target_paths(
    body: IRNode,
    clause: JPAmendmentClause,
) -> tuple[
    tuple[tuple[tuple[str, str], ...], ...],
    str,
    tuple[Residual, ...],
]:
    """Resolve quote references as one path or a typed target set.

    The exact-quote grammar uses the same typed reference carrier for a
    parent/child path (``第三条第一項``), an explicit conjunction
    (``第八条及び第九条``), and an inclusive range (``第三条から第五条まで``).
    Treating every reference tuple as a nested path made the latter two forms
    look absent and silently blocked otherwise executable source.  This
    helper admits only the bounded same-level conjunction/range shapes; mixed
    levels remain a named residual instead of being broadened heuristically.
    """

    refs = clause.target_path
    if len(refs) <= 1:
        if refs and refs[0].level == "table_of_contents":
            # ``目次中`` names the typed table-of-contents container, not a
            # numeric article path.  The law XML projection represents that
            # container as the unique ``hcontainer`` whose direct heading is
            # exactly ``目次``.  Select it from the IR tree; do not broaden to
            # every heading or infer a target from the quoted rendered text.
            paths: list[tuple[tuple[str, str], ...]] = []
            for path in tree_ops.find_all(body, "hcontainer", ""):
                node = tree_ops.resolve(body, path)
                if node is None:
                    continue
                if any(
                    child.kind is IRNodeKind.HEADING
                    and child.text.strip() == "目次"
                    for child in node.children
                ):
                    paths.append(tuple(path))
            return (
                tuple(dict.fromkeys(paths)),
                "japan.quote_target.table_of_contents.v1",
                (),
            )
        return _candidate_paths(body, refs), "japan.quote_target.direct.v1", ()

    source_start = clause.source_span.char_start
    old_open = clause.old_text.span.char_start - 1
    header_end = max(0, old_open - source_start)
    header = clause.surface_text[:header_end]
    between: list[str] = []
    for left, right in zip(refs, refs[1:], strict=False):
        left_end = left.span.char_end - source_start
        right_start = right.span.char_start - source_start
        if left_end < 0 or right_start < left_end or right_start > len(header):
            between.append("")
            continue
        between.append(header[left_end:right_start])

    same_level = len({reference.level for reference in refs}) == 1
    same_root = len({reference.root for reference in refs}) == 1
    direct_chain = _is_direct_reference_chain(refs)
    if direct_chain:
        return _candidate_paths(body, refs), "japan.quote_target.direct.v1", ()
    range_shape = len(refs) == 2 and (
        ("から" in between[0] and "まで" in header)
        or any(dash in between[0] for dash in _JAPAN_TARGET_RANGE_DASHES)
    )
    conjunction_shape = any(
        token in fragment
        for fragment in between
        for token in _JAPAN_TARGET_CONJUNCTION_TOKENS
    )

    if range_shape:
        if not same_level or not same_root:
            return (), "japan.quote_target.range_expansion.v1", (
                _quote_scope_residual(
                    clause,
                    "japan_quote_target_range_shape_unresolved",
                    "quote target range mixes structural levels or roots",
                ),
            )
        try:
            first = int(refs[0].label)
            last = int(refs[1].label)
        except ValueError:
            first = last = -1
        if first < 0 or last < first:
            return (), "japan.quote_target.range_expansion.v1", (
                _quote_scope_residual(
                    clause,
                    "japan_quote_target_range_label_unresolved",
                    "quote target range endpoints are not an increasing plain numeric label",
                ),
            )
        paths: list[tuple[tuple[str, str], ...]] = []
        for label in range(first, last + 1):
            expanded = replace(refs[0], label=str(label))
            paths.extend(_candidate_paths(body, (expanded,)))
        return (
            tuple(dict.fromkeys(paths)),
            "japan.quote_target.range_expansion.v1",
            (),
        )

    if conjunction_shape:
        if not same_root:
            return (), "japan.quote_target.conjunction_expansion.v1", (
                _quote_scope_residual(
                    clause,
                    "japan_quote_target_conjunction_shape_unresolved",
                    "quote target conjunction mixes structural levels or roots",
                ),
            )
        groups = _conjunction_reference_groups(refs, tuple(between))
        if groups is None:
            return (), "japan.quote_target.conjunction_expansion.v1", (
                _quote_scope_residual(
                    clause,
                    "japan_quote_target_conjunction_shape_unresolved",
                    "quote target conjunction does not form bounded typed paths",
                ),
            )
        paths = tuple(
            path
            for group in groups
            for path in _candidate_paths(body, group)
        )
        return (
            tuple(dict.fromkeys(paths)),
            "japan.quote_target.conjunction_expansion.v1",
            (),
        )

    return _candidate_paths(body, refs), "japan.quote_target.direct.v1", ()


def _quote_scope_residual(
    clause: JPAmendmentClause,
    kind: str,
    reason: str,
) -> Residual:
    return Residual(
        kind=kind,
        reason=reason,
        scope=clause.clause_id,
        source_unit_id=clause.source_unit_id,
        char_start=clause.source_span.char_start,
        char_end=clause.source_span.char_end,
        text=clause.surface_text,
        blocking=True,
    )


def _leaf_text_matches(
    node: IRNode,
    path: tuple[tuple[str, str], ...],
    old_text: str,
    *,
    surface_cache: dict[int, str] | None = None,
) -> tuple[_JPTextMatch, ...]:
    matches: list[_JPTextMatch] = []
    direct_match = _surface_text_match(node.text, old_text)
    # The Japanese XML lowering carries a source-derived surface on
    # ``ItemSentence``/``ParagraphSentence`` containers as well as a nested
    # ``Sentence`` leaf.  The container is the smallest stable writable region
    # for the quote family: replay may update its nested leaf projection while
    # the mutation boundary still names one explicit content region.
    if (
        direct_match is not None
        and direct_match.occurrence_count == 1
        and str(node.kind) in {"content", "preamble"}
    ):
        return (
            _JPTextMatch(
                text_path=path,
                occurrence_count=1,
                matched_text=direct_match.matched_text,
                match_rule_id=direct_match.match_rule_id,
            ),
        )
    child_contains = any(
        _surface_text_match(
            _node_surface(child, cache=surface_cache), old_text
        )
        for child in node.children
    )
    if not child_contains:
        if direct_match is not None:
            matches.append(
                _JPTextMatch(
                    text_path=path,
                    occurrence_count=direct_match.occurrence_count,
                    matched_text=direct_match.matched_text,
                    match_rule_id=direct_match.match_rule_id,
                )
            )
        return tuple(matches)
    for child in node.children:
        child_path = path + ((str(child.kind), child.label or ""),)
        if (
            _surface_text_match(
                _node_surface(child, cache=surface_cache), old_text
            )
            is not None
        ):
            matches.extend(
                _leaf_text_matches(
                    child,
                    child_path,
                    old_text,
                    surface_cache=surface_cache,
                )
            )
    return tuple(matches)


def _surface_text_match(text: str, old_text: str) -> _JPTextMatch | None:
    """Match exact quote text or one bounded presentation variant.

    House manifestations sometimes spell ruby as ``按(あん)分する`` while
    the e-Gov XML surface is ``按あん分する``.  The variant is admitted only
    when the quote contains exactly one parenthetical kana reading immediately
    after a CJK base run.  Exact source text always wins, including an exact
    duplicate (which remains ambiguous rather than falling through).
    """

    exact_count = text.count(old_text)
    if exact_count:
        return _JPTextMatch(
            text_path=(),
            occurrence_count=exact_count,
            matched_text=old_text,
        )
    normalized_old = old_text.translate(
        str.maketrans({character: _JP_DASH_SURFACE_CANONICAL for character in _JP_DASH_SURFACE_CHARS})
    )
    normalized_text = text.translate(
        str.maketrans(
            {
                character: _JP_DASH_SURFACE_CANONICAL
                for character in _JP_DASH_SURFACE_CHARS
            }
        )
    )
    if normalized_text != text:
        dash_count = normalized_text.count(normalized_old)
        if dash_count:
            first = normalized_text.find(normalized_old)
            return _JPTextMatch(
                text_path=(),
                occurrence_count=dash_count,
                matched_text=text[first : first + len(old_text)],
                match_rule_id=_JP_DASH_SURFACE_RULE_ID,
            )
    variant = _parenthetical_ruby_variant(old_text)
    if variant is None:
        return None
    variant_count = text.count(variant)
    if not variant_count:
        return None
    return _JPTextMatch(
        text_path=(),
        occurrence_count=variant_count,
        matched_text=variant,
        match_rule_id=_JP_RUBY_PARENTHETICAL_SURFACE_RULE_ID,
    )


def _parenthetical_ruby_variant(text: str) -> str | None:
    """Return the XML ruby surface for one tightly bounded parenthetical ruby."""

    opening, closing = "(", ")"
    if text.count(opening) != 1 or text.count(closing) != 1:
        return None
    open_index = text.find(opening)
    close_index = text.find(closing, open_index + 1)
    if open_index <= 0 or close_index <= open_index + 1:
        return None
    base = text[open_index - 1]
    if not _is_cjk(base):
        return None
    reading = text[open_index + 1 : close_index]
    if not all(_is_kana(character) for character in reading):
        return None
    return text[:open_index] + reading + text[close_index + 1 :]


def _is_cjk(character: str) -> bool:
    codepoint = ord(character)
    return (
        0x3400 <= codepoint <= 0x4DBF
        or 0x4E00 <= codepoint <= 0x9FFF
        or character in "々〇〆ヶ"
    )


def _is_kana(character: str) -> bool:
    codepoint = ord(character)
    return (
        0x3040 <= codepoint <= 0x309F
        or 0x30A0 <= codepoint <= 0x30FF
        or character in "ーゝゞヽヾ"
    )


def _node_surface(node: IRNode, *, cache: dict[int, str] | None = None) -> str:
    """Return one node's source surface, with an ephemeral dossier cache.

    The cache is deliberately keyed only by the immutable node object identity
    and is scoped to one dossier invocation.  It is a performance projection;
    it never participates in target identity, semantic matching, or replay
    authority.
    """

    if cache is not None:
        cached = cache.get(id(node))
        if cached is not None:
            return cached
    if not node.children:
        surface = node.text
    else:
        surface = node.text + "".join(
            _node_surface(child, cache=cache) for child in node.children
        )
    if cache is not None:
        cache[id(node)] = surface
    return surface


__all__ = [
    "JPQuoteResolution",
    "JPTargetCandidate",
    "JPSupplementaryRootCompoundTarget",
    "resolve_japanese_quote_target",
    "resolve_japanese_structural_target",
]
