"""EU Amendment -> LawVM IR Operation parser.

The old Stanza-based parser has been removed. This module now provides only a
minimal compatibility parser so the EU replay scaffolding remains importable
until the EU frontend is rebuilt properly.
"""

import re
from dataclasses import dataclass

from lawvm.core.diagnostic_records import diagnostic_detail
from lawvm.core.frozen_values import FrozenDiagnosticValue
from lawvm.core.ir import LegalAddress, LegalOperation, OperationSource
from lawvm.core.regex_safety import compile_classifier_regex
from lawvm.core.semantic_types import StructuralAction
from lawvm.core.quirks_disposition import QuirksDisposition

VERB_MAPPING = {
    "replace": "replace",
    "insert": "insert",
    "add": "insert",
    "delete": "repeal",
    "repeal": "repeal",
    "amend": "replace",
}

UNSUPPORTED_ACTION_VERBS = frozenset(
    {
        "expire",
        "move",
        "renumber",
        "suspend",
        "transfer",
    }
)

UNKNOWN_OPERATIVE_ACTION_VERBS = frozenset(
    {
        "modified",
        "modifies",
        "modify",
        "substituted",
        "substitutes",
        "substitute",
        "varied",
        "varies",
        "vary",
    }
)

# Verb-regex hits are residuals, not apply authority. ``apply_eu_ops`` refuses
# any op carrying this tag or witness. ``lower_amending_act`` is the typed
# lowerer and is not fed by this parser.
EU_OPS_PARSER_REGEX_RESIDUAL = "eu_ops_parser_regex_residual"

KIND_MAPPING = {
    "article": "article",
    "paragraph": "paragraph",
    "point": "point",
    "annex": "annex",
    "recital": "recital",
    "subparagraph": "subparagraph",
    "chapter": "chapter",
    "division": "division",
}

_CONTEXT_RE = compile_classifier_regex(
    r"\b(in|to)\s+(Article|Chapter|Division)\s+([0-9A-Za-z]+)\b",
    re.I,
    classifier_id="eu.ops_parser.context_re",
)
_TARGET_RE = compile_classifier_regex(
    r"\b(Article|paragraph|point|annex|recital|subparagraph|chapter|division)\s+([0-9A-Za-z().-]+)\b",
    re.I,
    classifier_id="eu.ops_parser.target_re",
)

@dataclass
class EUOpsParserDiagnostic:
    rule_id: str
    family: str
    phase: str
    reason: str
    source_excerpt: str
    blocking: bool = False
    strict_disposition: str = "record"
    quirks_disposition: QuirksDisposition = QuirksDisposition.RECORD

    def as_detail(self) -> dict[str, FrozenDiagnosticValue]:
        return diagnostic_detail(
            rule_id=self.rule_id,
            family=self.family,
            phase=self.phase,
            reason=self.reason,
            blocking=self.blocking,
            strict_disposition=self.strict_disposition,
            quirks_disposition=self.quirks_disposition,
            source_excerpt=self.source_excerpt,
        )


@dataclass
class EUOpsParser:
    """Minimal compatibility parser for EU Regulation amendments."""

    def __init__(self, model_dir: str | None = None, cache_dir: str | None = None):
        self.model_dir = model_dir
        self.cache_dir = cache_dir
        self.diagnostics: list[EUOpsParserDiagnostic] = []

    def extract_ops(self, text: str) -> list[LegalOperation]:
        """Extract LegalOperations from amendment text with shallow regexes."""
        self.diagnostics = []
        corrigenda_ops = self._extract_corrigenda_ops(text)
        corrigenda_spans = self._corrigenda_formula_spans(text)
        ordinary_text = self._mask_spans(text, corrigenda_spans)

        ops: list[LegalOperation] = list(corrigenda_ops)
        context_path: list[tuple[str, str]] = []
        for segment in re.split(r"[;\n]+", ordinary_text):
            segment = segment.strip()
            if not segment:
                continue

            lowered = segment.lower()
            action = next(
                (mapped for verb, mapped in VERB_MAPPING.items() if re.search(rf"\b{verb}\w*\b", lowered)),
                None,
            )
            if action is None:
                unsupported_verb = next(
                    (
                        verb
                        for verb in UNSUPPORTED_ACTION_VERBS
                        if re.search(rf"\b{verb}\w*\b", lowered)
                    ),
                    None,
                )
                if unsupported_verb is not None:
                    self._record_diagnostic(
                        rule_id="eu_ops_parser_unsupported_action_segment",
                        reason=(
                            "EU parser saw an operative-looking amendment segment with an unsupported "
                            f"action verb: {unsupported_verb}"
                        ),
                        source_excerpt=segment,
                        family="unsupported_action",
                        blocking=True,
                        strict_disposition="block",
                    )
                else:
                    unknown_operative_verb = next(
                        (
                            verb
                            for verb in UNKNOWN_OPERATIVE_ACTION_VERBS
                            if re.search(rf"\b{verb}\w*\b", lowered)
                        ),
                        None,
                    )
                    if unknown_operative_verb is not None and _TARGET_RE.search(segment):
                        self._record_diagnostic(
                            rule_id="eu_ops_parser_unknown_operative_segment",
                            reason=(
                                "EU parser saw an operative-looking amendment segment with a target "
                                f"but no supported action mapping for verb: {unknown_operative_verb}"
                            ),
                            source_excerpt=segment,
                            family="unsupported_action",
                            blocking=True,
                            strict_disposition="block",
                        )
                continue
            action_kind = StructuralAction(action)
            segment_op_count = 0

            context_match = _CONTEXT_RE.search(segment)
            if context_match:
                context_kind = KIND_MAPPING[context_match.group(2).lower()]
                context_path = [(context_kind, context_match.group(3).strip("()."))]

            for index, match in enumerate(_TARGET_RE.finditer(segment), start=1):
                raw_kind = match.group(1).lower()
                raw_label = match.group(2).strip("().")
                if (
                    raw_kind in {"article", "chapter", "division"}
                    and context_match
                    and match.start() == context_match.start(2)
                ):
                    continue
                kind = KIND_MAPPING.get(raw_kind)
                if not kind or not raw_label:
                    continue
                path = tuple(context_path + [(kind, raw_label)])
                # An annex named as the FIRST (unscoped) path step lives in the
                # ``supplements`` compartment root (§5.3 / §7 delta #6) — the EU
                # materializer dispatches it to the annex lane off ``root_kind()``.
                # This stamps ``root="supplements"`` on exactly the addresses the
                # retired ``path_steps[0][0] == "annex"`` sniff selected (an annex
                # UNDER an Article/Chapter/Division context has a non-annex path[0]
                # and stays body-rooted, byte-identical to before).
                addr_root = "supplements" if path[0][0] == "annex" else None
                ops.append(
                    self._regex_residual_op(
                        op_id=f"eu-compat-{len(ops) + 1}-{index}",
                        sequence=len(ops) + 1,
                        action=action_kind,
                        path=path,
                        root=addr_root,
                    )
                )
                segment_op_count += 1
            if segment_op_count == 0:
                self._record_diagnostic(
                    rule_id="eu_ops_parser_segment_unparsed",
                    reason="EU parser saw an amendment verb but could not lower any target from the segment",
                    source_excerpt=segment,
                )

        return ops

    def _corrigenda_formula_spans(self, text: str) -> list[tuple[int, int]]:
        return [match.span() for match in re.finditer(r"for\s*:(.*?)read\s*:(.*?)(;|\.|\n|$)", text, re.S | re.I)]

    def _mask_spans(self, text: str, spans: list[tuple[int, int]]) -> str:
        if not spans:
            return text
        chars = list(text)
        for start, end in spans:
            for index in range(start, end):
                chars[index] = "\n" if chars[index] in ";\n." else " "
        return "".join(chars)

    def _extract_corrigenda_ops(self, text: str) -> list[LegalOperation]:
        """Specific handling for EU Corrigenda 'for: ... read: ...' formulas."""
        ops: list[LegalOperation] = []

        for match in re.finditer(r"for\s*:(.*?)read\s*:(.*?)(;|\.|\n|$)", text, re.S | re.I):
            content_before = text[: match.start()]
            target_match = list(re.finditer(r"(Article|paragraph|point)\s+([0-9a-zA-Z\(\)\.]+)", content_before, re.I))
            if not target_match:
                self._record_diagnostic(
                    rule_id="eu_ops_parser_corrigendum_target_missing",
                    reason="EU corrigendum formula had no preceding Article, paragraph, or point target",
                    source_excerpt=match.group(0),
                )
                continue

            last_target = target_match[-1]
            kind = last_target.group(1).lower()
            num = last_target.group(2).strip("(). :")
            path = ((kind, num),)

            ops.append(
                self._regex_residual_op(
                    op_id=f"corrigenda-{len(ops) + 1}",
                    sequence=len(ops) + 1,
                    action=StructuralAction.REPLACE,
                    path=path,
                    root=None,
                )
            )

        return ops

    def _regex_residual_op(
        self,
        *,
        op_id: str,
        sequence: int,
        action: StructuralAction,
        path: tuple[tuple[str, str], ...],
        root: str | None,
    ) -> LegalOperation:
        """Mint a non-executable residual. Apply must not treat the verb hit as authority."""
        return LegalOperation(
            op_id=op_id,
            sequence=sequence,
            action=action,
            target=LegalAddress(path=path, root=root),
            source=OperationSource(statute_id="unknown"),
            provenance_tags=(
                f"ir_apply_class={self._apply_class(action, path)}",
                EU_OPS_PARSER_REGEX_RESIDUAL,
            ),
            witness_rule_id=EU_OPS_PARSER_REGEX_RESIDUAL,
        )

    def _record_diagnostic(
        self,
        *,
        rule_id: str,
        reason: str,
        source_excerpt: str,
        family: str = "extraction_gap",
        blocking: bool = False,
        strict_disposition: str = "record",
    ) -> None:
        self.diagnostics.append(
            EUOpsParserDiagnostic(
                rule_id=rule_id,
                family=family,
                phase="extraction",
                reason=reason,
                source_excerpt=" ".join(source_excerpt.split())[:240],
                blocking=blocking,
                strict_disposition=strict_disposition,
            )
        )

    def _apply_class(self, action: StructuralAction, path: tuple[tuple[str, str], ...]) -> str:
        has_sub = len(path) > 1
        if action == StructuralAction.REPLACE:
            return "subsection_replace" if has_sub else "whole_section_replace"
        if action == StructuralAction.INSERT:
            return "subsection_insert" if has_sub else "whole_section_insert"
        if action == StructuralAction.REPEAL:
            return "subsection_repeal" if has_sub else "whole_section_repeal"
        return "unknown"
