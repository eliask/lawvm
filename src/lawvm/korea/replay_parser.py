"""Typed Korean amendment parser and source-language carriers.

This module owns the Korean drafting recognizer and its typed claims. It is
independent of replay: parsing proposes typed operations and residuals, while
the replay module owns lowering, tree writes, and point-in-time accounting.
"""

import re
from bisect import bisect_right
from dataclasses import dataclass
from enum import StrEnum

from lawvm.core.ir import IRNode, LegalAddress
from lawvm.core.regex_safety import PrefilteredPattern, compile_classifier_regex
from lawvm.core.semantic_types import IRNodeKind

_ARTICLE_ANCHOR_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조",
    classifier_id="kr.replay.quoted_replacement.article_anchor.v1",
)
_OPERATIVE_TARGET_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[^\n]{0,160}중",
    classifier_id="kr.replay.quoted_replacement.operative_target_prefilter.v1",
)
_HEADING_TARGET_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[ \t]*의[ \t]*제목",
    classifier_id="kr.replay.heading_replacement.target_prefilter.v1",
)
_HEADING_VARIANT_TARGET_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조의[0-9]{1,2}[ \t]*의[ \t]*제목",
    classifier_id="kr.replay.heading_replacement.variant_target_prefilter.v1",
)
_ARTICLE_REPLACEMENT_PREFILTER_RE = compile_classifier_regex(
    r"(?:제[0-9]{1,4}조|제[0-9]{1,4}조의[0-9]{1,2}|"
    r"제[0-9]{1,4}의[0-9]{1,2}조)"
    r"[ \t]*[을를][ \t]*다음과[ \t]*같이[ \t]*한다[.]",
    classifier_id="kr.replay.article_replacement.flat.target_prefilter.v2",
)
_ARTICLE_INSERTION_PREFILTER_RE = compile_classifier_regex(
    r"(?:"
    r"(?:제[0-9]{1,4}조|제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}의[0-9]{1,2}조)"
    r"[ \t]*[을를][ \t]*신설한다[.]|"
    r"(?:제[0-9]{1,4}조|제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}의[0-9]{1,2}조)"
    r"[ \t]*[을를][ \t]*다음과[ \t]*같이[ \t]*신설한다[.]"
    r")",
    classifier_id="kr.replay.article_insertion.flat.target_prefilter.v2",
)
_ARTICLE_INSERTION_GROUP_PREFILTER_RE = compile_classifier_regex(
    r"(?:"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)[ \t]*(?:및|,|·|ㆍ)[ \t]*"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)"
    r"|"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)[ \t]*(?:및|,|·|ㆍ)[ \t]*"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)[ \t]*(?:및|,|·|ㆍ)[ \t]*"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)"
    r")[ \t]*(?:[을를][ \t]*신설한다[.]|"
    r"[을를][ \t]*다음과[ \t]*같이[ \t]*신설한다[.]|"
    r"[을를][ \t]*각각[ \t]*신설한다[.]|"
    r"[을를][ \t]*각각[ \t]*다음과[ \t]*같이[ \t]*신설한다[.])",
    classifier_id="kr.replay.article_insertion.group_target_prefilter.v1",
)
_ARTICLE_REPLACEMENT_GROUP_PREFILTER_RE = compile_classifier_regex(
    r"(?:"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)[ \t]*(?:및|,|·|ㆍ)[ \t]*"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)"
    r"|"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)[ \t]*(?:및|,|·|ㆍ)[ \t]*"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)[ \t]*(?:및|,|·|ㆍ)[ \t]*"
    r"(?:제[0-9]{1,4}조의[0-9]{1,2}|제[0-9]{1,4}조)"
    r")[ \t]*[을를][ \t]*각각[ \t]*다음과 같이 한다[.]",
    classifier_id="kr.replay.article_replacement.group_target_prefilter.v1",
)
_ARTICLE_INSERTION_RANGE_PREFILTER_RE = compile_classifier_regex(
    r"(?:제[0-9]{1,4}조)[ \t]*(?:부터|내지)[ \t]*"
    r"(?:제[0-9]{1,4}조)[ \t]*(?:까지[ \t]*|[ \t]*)[을를][ \t]*각각[ \t]*"
    r"(?:다음과 같이[ \t]*|[ \t]*)신설한다[.]",
    classifier_id="kr.replay.article_insertion.range_target_prefilter.v1",
)
_ARTICLE_REPLACEMENT_RANGE_PREFILTER_RE = compile_classifier_regex(
    r"(?:제[0-9]{1,4}조)[ \t]*(?:부터|내지)[ \t]*"
    r"(?:제[0-9]{1,4}조)[ \t]*(?:까지[ \t]*|[ \t]*)[을를][ \t]*각각[ \t]*"
    r"다음과[ \t]*같이[ \t]*한다[.]",
    classifier_id="kr.replay.article_replacement.range_target_prefilter.v1",
)
_ARTICLE_REPEAL_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조(?=[ \t]*[을를][ \t]*삭제한다[.])",
    classifier_id="kr.replay.article_repeal.target_prefilter.v1",
)
_ARTICLE_REPEAL_VARIANT_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조의[0-9]{1,2}(?=[ \t]*[을를][ \t]*삭제한다[.])",
    classifier_id="kr.replay.article_repeal.variant_target_prefilter.v1",
)
_ARTICLE_REPEAL_GROUP_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[ \t]*(?:및|,|·|ㆍ)[ \t]*제[0-9]{1,4}조[ \t]*[을를][ \t]*각각[ \t]*삭제한다[.]",
    classifier_id="kr.replay.article_repeal.group_target_prefilter.v1",
)
_ARTICLE_REPEAL_RANGE_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조.{0,16}(?:내지|부터).{0,16}제[0-9]{1,4}조.{0,12}삭제한다[.]",
    classifier_id="kr.replay.article_repeal.range_target_prefilter.v1",
)
_ARTICLE_CONTEXT_CITATION_PREFIX_RE = compile_classifier_regex(
    r"(?:법|영|령|조례|규칙|시행령|시행규칙)[ \t]*$",
    classifier_id="kr.replay.target_resolution.citation_anchor_prefilter.v1",
)
_SCOPED_REPEAL_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[^\n]{0,80}제[0-9]{1,4}(항|호|목)[^\n]{0,20}삭제한다[.]",
    classifier_id="kr.replay.scoped_repeal.target_prefilter.v1",
)
_QUOTED_SHORTHAND_PREFILTER_RE = compile_classifier_regex(
    r"동조[ \t]*제[0-9]{1,4}(?:항|호|목)[^중\n]{0,80}중[ \t]*[\"“]",
    classifier_id="kr.replay.quoted_replacement.shorthand_target_prefilter.v1",
)
_SAME_CHILD_SHORTHAND_PREFILTER_RE = compile_classifier_regex(
    r"동(?:항|호|목)[ \t]*중[ \t]*[\"“]",
    classifier_id="kr.replay.quoted_replacement.same_child_shorthand_prefilter.v1",
)
_QUOTED_DELETION_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[^\n]{0,160}중[^\n]{0,180}"
    r"삭제(?:한다|하고|하며|하되)[.]?",
    classifier_id="kr.replay.quoted_deletion.target_prefilter.v1",
)
_SCOPED_REPEAL_SHORTHAND_PREFILTER_RE = compile_classifier_regex(
    r"동조[ \t]*제[0-9]{1,4}(항|호|목)[을를][ \t]*삭제한다[.]",
    classifier_id="kr.replay.scoped_repeal.shorthand_target_prefilter.v1",
)
_SCOPED_REPEAL_SAME_ARTICLE_ANCHOR_RE = compile_classifier_regex(
    r"같은[ \t]*조",
    classifier_id="kr.replay.scoped_repeal.same_article_anchor_prefilter.v1",
)
_SCOPED_REPLACEMENT_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[^\n]{0,120}제[0-9]{1,4}(항|호|목)[을를][ \t]*다음과 같이 한다[.]",
    classifier_id="kr.replay.scoped_replacement.target_prefilter.v1",
)
_SCOPED_REPLACEMENT_ALL_CHILDREN_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[^\n]{0,80}제[0-9]{1,4}항[ \t]*각[ \t]*호[을를][ \t]*"
    r"다음과 같이 한다[.]",
    classifier_id="kr.replay.scoped_replacement.all_children_prefilter.v1",
)
_SCOPED_REPLACEMENT_GROUP_PREFILTER_RE = compile_classifier_regex(
    r"(?:제[0-9]{1,4}조|제[0-9]{1,4}조의[0-9]{1,2})제[0-9]{1,4}(?:항|호|목)[^\n]{0,100}(?:및|,|·|ㆍ)[^\n]{0,100}각각[ \t]*다음과 같이 한다[.]",
    classifier_id="kr.replay.scoped_replacement.group_target_prefilter.v1",
)
_SCOPED_REPLACEMENT_GROUP_SHORTHAND_PREFILTER_RE = compile_classifier_regex(
    r"(?:동조|같은[ \t]*조)[ \t]*제[0-9]{1,4}(?:항|호|목)[^\n]{0,100}(?:및|,|·|ㆍ)[^\n]{0,100}각각[ \t]*다음과 같이 한다[.]",
    classifier_id="kr.replay.scoped_replacement.group_shorthand_target_prefilter.v1",
)
_SCOPED_REPLACEMENT_RANGE_PREFILTER_RE = compile_classifier_regex(
    r"(?:제[0-9]{1,4}조|동조|같은[ \t]*조)[^\n]{0,80}"
    r"제[0-9]{1,4}(?:항|호|목)[^\n]{0,80}(?:내지|부터)[^\n]{0,80}"
    r"제[0-9]{1,4}(?:항|호|목)[^\n]{0,80}[을를][ \t]*각각[ \t]*"
    r"다음과 같이 한다[.]",
    classifier_id="kr.replay.scoped_replacement.range_target_prefilter.v1",
)
_SCOPED_INSERTION_PREFILTER_RE = compile_classifier_regex(
    r"제[0-9]{1,4}조[^\n]{0,120}에[ \t]*제[0-9]{1,4}(항|호|목)[을를][ \t]*(?:다음과 같이 )?신설한다[.]",
    classifier_id="kr.replay.scoped_insertion.target_prefilter.v1",
)
_SCOPED_INSERTION_SHORTHAND_PREFILTER_RE = compile_classifier_regex(
    r"동조[ \t]*에[ \t]*제[0-9]{1,4}(항|호|목)[을를][ \t]*(?:다음과 같이 )?신설한다[.]",
    classifier_id="kr.replay.scoped_insertion.shorthand_target_prefilter.v1",
)
_SCOPED_INSERTION_RANGE_PREFILTER_RE = compile_classifier_regex(
    r"(?:제[0-9]{1,4}조|동조)[^\n]{0,80}제[0-9]{1,4}(항|호|목)[^\n]{0,80}(?:내지|부터)[^\n]{0,80}제[0-9]{1,4}(항|호|목)[^\n]{0,80}신설한다[.]",
    classifier_id="kr.replay.scoped_insertion.range_target_prefilter.v1",
)
_SCOPED_INSERTION_GROUP_PREFILTER_RE = compile_classifier_regex(
    r"(?:제[0-9]{1,4}조|동조|같은[ \t]*조)[^\n]{0,160}에[ \t]*제[0-9]{1,4}(?:항|호|목)[^\n]{0,100}(?:및|,|·|ㆍ)[^\n]{0,100}각각[ \t]*(?:다음과 같이 )?신설한다[.]",
    classifier_id="kr.replay.scoped_insertion.group_target_prefilter.v1",
)
_ARTICLE_PARAGRAPH_MARKER_ORDER = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
_ARTICLE_PARAGRAPH_MARKERS = frozenset(_ARTICLE_PARAGRAPH_MARKER_ORDER)
# Korean ``목`` ordinals are a finite, source-language label set.  Keeping
# this explicit prevents ordinary heading words followed by a closing
# parenthesis (for example ``(등록 등)``) from being mistaken for a nested
# subitem marker by the flat-payload residual guard.
_KOREAN_SUBITEM_LABELS = frozenset("가나다라마바사아자차카타파하")
_OPERATIVE_ANCHOR_PHRASES = (
    "다음과 같이 개정한다.",
    "다음과 같이 한다.",
    "다음과같이 개정한다.",
    "다음과같이 한다.",
)

class KoreanReplayStatus(StrEnum):
    """Semantic result of the typed operation fold."""

    EXACT = "exact"
    TARGET_EXACT = "target_exact"
    DIVERGENT = "divergent"
    BLOCKED = "blocked"
    UNRESOLVED = "unresolved"


class KoreanStrictStatus(StrEnum):
    """Whether the result is admissible as a strict legal-state claim."""

    EXACT = "exact"
    BLOCKED = "blocked"


class KoreanTargetDistribution(StrEnum):
    """How a typed target list distributes one replacement payload.

    ``EXPLICIT_EACH`` is the ordinary ``각각`` construction.  The
    ``COORDINATED_EACH`` form is a plural article insertion whose source
    grammar distributes one body to each explicitly listed article without
    spelling ``각각``; it is admitted only after exact body splitting.
    ``SINGLE_REPLACEMENT`` form is a narrower drafting production: one
    quoted old/new pair follows an explicit target list, so the source
    grammar supplies one identical replacement for every listed target.  It
    is kept as a typed value (rather than inferred during replay) and is
    accompanied by a non-blocking parser finding.
    """

    EXPLICIT_EACH = "explicit_each"
    COORDINATED_EACH = "coordinated_each"
    SINGLE_REPLACEMENT = "single_replacement"
    RANGE_EACH = "range_each"
    ALL_CHILDREN = "all_children"


@dataclass(frozen=True, slots=True)
class KoreanGazetteWitness:
    """Verified archive footing for an independent Gazette artifact."""

    locator: str
    sha256: str
    byte_length: int

    def __post_init__(self) -> None:
        if not self.locator:
            raise ValueError("KoreanGazetteWitness.locator is required")
        if re.fullmatch(r"[0-9a-f]{64}", self.sha256) is None:
            raise ValueError("KoreanGazetteWitness.sha256 must be hexadecimal SHA-256")
        if self.byte_length <= 0:
            raise ValueError("KoreanGazetteWitness.byte_length must be positive")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "locator": self.locator,
            "sha256": self.sha256,
            "byte_length": self.byte_length,
        }


@dataclass(frozen=True, slots=True)
class KoreanRevisionChainWitness:
    """Verified source-history footing for the supplied pre/post pair."""

    pre_locator: str
    post_locator: str
    history_locator: str
    sha256: str
    byte_length: int
    normalization_rule_id: str = "kr.history.locator_exact.v1"

    def __post_init__(self) -> None:
        if not self.pre_locator or not self.post_locator or not self.history_locator:
            raise ValueError("KoreanRevisionChainWitness locators are required")
        if re.fullmatch(r"[0-9a-f]{64}", self.sha256) is None:
            raise ValueError("KoreanRevisionChainWitness.sha256 must be hexadecimal SHA-256")
        if self.byte_length <= 0:
            raise ValueError("KoreanRevisionChainWitness.byte_length must be positive")
        if not self.normalization_rule_id:
            raise ValueError("KoreanRevisionChainWitness.normalization_rule_id is required")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "pre_locator": self.pre_locator,
            "post_locator": self.post_locator,
            "history_locator": self.history_locator,
            "sha256": self.sha256,
            "byte_length": self.byte_length,
            "normalization_rule_id": self.normalization_rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanReplayFinding:
    """Typed replay residual; findings never grant replay authority."""

    code: str
    message: str
    source_snippet: str = ""
    blocking: bool = False

    def __post_init__(self) -> None:
        if not self.code or not self.message:
            raise ValueError("KoreanReplayFinding requires code and message")
        if len(self.source_snippet) > 400:
            raise ValueError("KoreanReplayFinding.source_snippet must be <= 400 characters")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "source_snippet": self.source_snippet,
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedTarget:
    """Structured Korean provision target owned by the quoted-clause parser."""

    article: str
    article_variant: str = ""
    paragraph: str | None = None
    item: str | None = None
    subitem: str | None = None

    def __post_init__(self) -> None:
        if not self.article.isdigit() or int(self.article) < 1:
            raise ValueError("KoreanQuotedTarget.article must be a positive number")
        if self.article_variant and not self.article_variant.isdigit():
            raise ValueError("KoreanQuotedTarget.article_variant must be numeric")
        if self.subitem is not None and self.item is None:
            raise ValueError("KoreanQuotedTarget.subitem requires an item")

    @property
    def article_label(self) -> str:
        return (
            f"{self.article}의{self.article_variant}"
            if self.article_variant
            else self.article
        )

    def address(self) -> LegalAddress:
        path: list[tuple[str, str]] = [("section", self.article_label)]
        if self.paragraph is not None:
            path.append(("paragraph", self.paragraph))
        if self.item is not None:
            path.append(("item", self.item))
        if self.subitem is not None:
            path.append(("subitem", self.subitem))
        return LegalAddress(path=tuple(path))

    def to_jsonable(self) -> dict[str, object]:
        return {
            "article": self.article,
            "article_variant": self.article_variant,
            "paragraph": self.paragraph,
            "item": self.item,
            "subitem": self.subitem,
            "address": str(self.address()),
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedTargetSet:
    """Typed target set for a shared ``... 중 ... 각각 ...`` clause.

    A target list is not equivalent to a single target.  The set keeps every
    explicitly written target, so a later replay seam can require exact
    cardinality and never widen a mutation to a neighbouring provision.
    """

    targets: tuple[KoreanQuotedTarget, ...]
    distribution: KoreanTargetDistribution = KoreanTargetDistribution.EXPLICIT_EACH

    def __post_init__(self) -> None:
        if not self.targets:
            raise ValueError("KoreanQuotedTargetSet requires at least one target")
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("KoreanQuotedTargetSet targets must be unique")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "targets": [target.to_jsonable() for target in self.targets],
            "distribution": self.distribution.value,
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedReplacement:
    """One exact old/new pair from a quoted replacement clause."""

    old_text: str
    new_text: str

    def __post_init__(self) -> None:
        if not self.old_text:
            raise ValueError("KoreanQuotedReplacement.old_text is required")
        if not self.new_text:
            raise ValueError("KoreanQuotedReplacement.new_text is required")

    def to_jsonable(self) -> dict[str, str]:
        return {"old_text": self.old_text, "new_text": self.new_text}


@dataclass(frozen=True, slots=True)
class KoreanQuotedRenumber:
    """Typed same-parent child relabel carried by a quoted replacement.

    Older Korean amendment drafting may finish a quoted replacement sequence
    with ``하여 이를 제N항으로 하고``.  The text replacements and the
    relabel are one source clause, but they are different legal operations:
    the latter changes identity and therefore must remain an explicit
    migration carrier rather than being treated as connective prose.
    """

    source: KoreanQuotedTarget
    destination: KoreanQuotedTarget
    rule_id: str = "kr.replay.quoted_replacement.renumber.v1"

    def __post_init__(self) -> None:
        source_path = self.source.address().path
        destination_path = self.destination.address().path
        if source_path[:-1] != destination_path[:-1]:
            raise ValueError("KoreanQuotedRenumber requires a same-parent destination")
        if self.source.address().leaf_kind() != self.destination.address().leaf_kind():
            raise ValueError("KoreanQuotedRenumber must preserve the child kind")
        if source_path == destination_path:
            raise ValueError("KoreanQuotedRenumber destination must differ from source")
        if not self.rule_id:
            raise ValueError("KoreanQuotedRenumber.rule_id is required")

    def to_jsonable(self) -> dict[str, object]:
        return {
            "source": self.source.to_jsonable(),
            "destination": self.destination.to_jsonable(),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedReplacementClaim:
    """Typed parser output for one grouped Korean replacement clause."""

    target: KoreanQuotedTarget
    replacements: tuple[KoreanQuotedReplacement, ...]
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.quoted_replacement.v1"
    target_set: KoreanQuotedTargetSet | None = None
    replace_all_occurrences: bool = False
    continuation_deletions: tuple[str, ...] = ()
    continuation_renumber: KoreanQuotedRenumber | None = None

    def __post_init__(self) -> None:
        if not self.replacements:
            raise ValueError("KoreanQuotedReplacementClaim requires replacements")
        if not self.clause_text:
            raise ValueError("KoreanQuotedReplacementClaim.clause_text is required")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanQuotedReplacementClaim.source_span must be non-empty")
        if self.target_set is not None and self.target not in self.target_set.targets:
            raise ValueError("KoreanQuotedReplacementClaim.target must be in target_set")
        if any(not deleted_text for deleted_text in self.continuation_deletions):
            raise ValueError("KoreanQuotedReplacementClaim.continuation_deletions must be non-empty")
        if self.continuation_renumber is not None:
            if self.continuation_renumber.source != self.target:
                raise ValueError(
                    "KoreanQuotedReplacementClaim.continuation_renumber must use the claim target"
                )
            if self.target_set is not None:
                raise ValueError(
                    "KoreanQuotedReplacementClaim.continuation_renumber cannot distribute over a target set"
                )

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        """All exact targets owned by this claim, in source order."""

        return self.target_set.targets if self.target_set is not None else (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable() if self.target_set else None,
            "replacements": [replacement.to_jsonable() for replacement in self.replacements],
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
            "replace_all_occurrences": self.replace_all_occurrences,
            "continuation_deletions": list(self.continuation_deletions),
            "continuation_renumber": (
                self.continuation_renumber.to_jsonable()
                if self.continuation_renumber is not None
                else None
            ),
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedDeletionClaim:
    """Typed claim for deleting one exact quoted text span.

    Korean amendment prose commonly uses ``중 "..."을 삭제한다`` (or the
    connective ``삭제하고``) alongside quoted replacements.  The deletion is
    a text-level effect, not a structural repeal; retaining it as its own
    carrier keeps the action family explicit and lets replay lower it to the
    shared ``TextPatchKindEnum.DELETE`` seam.
    """

    target: KoreanQuotedTarget
    deleted_text: str
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.quoted_deletion.v1"
    target_set: KoreanQuotedTargetSet | None = None

    def __post_init__(self) -> None:
        if not self.deleted_text:
            raise ValueError("KoreanQuotedDeletionClaim.deleted_text is required")
        if not self.clause_text:
            raise ValueError("KoreanQuotedDeletionClaim.clause_text is required")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanQuotedDeletionClaim.source_span must be non-empty")
        if self.target_set is not None and self.target not in self.target_set.targets:
            raise ValueError("KoreanQuotedDeletionClaim.target must be in target_set")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets if self.target_set is not None else (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable() if self.target_set else None,
            "deleted_text": self.deleted_text,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedInsertionClaim:
    """Typed claim for inserting quoted text immediately before/after an anchor."""

    target: KoreanQuotedTarget
    anchor_text: str
    insertion_text: str
    placement: str
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.quoted_insertion.v1"
    target_set: KoreanQuotedTargetSet | None = None

    def __post_init__(self) -> None:
        if not self.anchor_text:
            raise ValueError("KoreanQuotedInsertionClaim.anchor_text is required")
        if not self.insertion_text:
            raise ValueError("KoreanQuotedInsertionClaim.insertion_text is required")
        if self.placement not in {"before", "after"}:
            raise ValueError("KoreanQuotedInsertionClaim.placement must be before or after")
        if not self.clause_text:
            raise ValueError("KoreanQuotedInsertionClaim.clause_text is required")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanQuotedInsertionClaim.source_span must be non-empty")
        if self.target_set is not None and self.target not in self.target_set.targets:
            raise ValueError("KoreanQuotedInsertionClaim.target must be in target_set")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets if self.target_set is not None else (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable() if self.target_set else None,
            "anchor_text": self.anchor_text,
            "insertion_text": self.insertion_text,
            "placement": self.placement,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedInsertion:
    """One exact anchor/insertion pair from a quoted insertion sequence."""

    anchor_text: str
    insertion_text: str
    placement: str

    def __post_init__(self) -> None:
        if not self.anchor_text:
            raise ValueError("KoreanQuotedInsertion.anchor_text is required")
        if not self.insertion_text:
            raise ValueError("KoreanQuotedInsertion.insertion_text is required")
        if self.placement not in {"before", "after"}:
            raise ValueError("KoreanQuotedInsertion.placement must be before or after")

    def to_jsonable(self) -> dict[str, str]:
        return {
            "anchor_text": self.anchor_text,
            "insertion_text": self.insertion_text,
            "placement": self.placement,
        }


@dataclass(frozen=True, slots=True)
class KoreanQuotedInsertionGroupClaim:
    """Typed claim for coordinated quoted insertions and one mixed tail.

    The ordinary form contains two or more insertion pairs.  A narrow mixed
    continuation may append quoted replacements to the same target after the
    insertion sequence (``... 삽입하고 "old"를 "new"로 한다``).  The tail is
    carried as a separate typed replacement sequence so action family and
    source order remain explicit; it is never reconstructed from raw prose in
    replay.
    """

    target: KoreanQuotedTarget
    insertions: tuple[KoreanQuotedInsertion, ...]
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.quoted_insertion.group.v1"
    target_set: KoreanQuotedTargetSet | None = None
    continuation_replacements: tuple[KoreanQuotedReplacement, ...] = ()

    def __post_init__(self) -> None:
        if not self.insertions:
            raise ValueError("KoreanQuotedInsertionGroupClaim requires insertions")
        if len(self.insertions) < 2 and not self.continuation_replacements:
            raise ValueError(
                "KoreanQuotedInsertionGroupClaim requires at least two insertions "
                "unless it carries a typed continuation replacement"
            )
        if not self.clause_text:
            raise ValueError("KoreanQuotedInsertionGroupClaim.clause_text is required")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanQuotedInsertionGroupClaim.source_span must be non-empty")
        if self.target_set is not None and self.target not in self.target_set.targets:
            raise ValueError("KoreanQuotedInsertionGroupClaim.target must be in target_set")
        if any(
            not replacement.old_text or not replacement.new_text
            for replacement in self.continuation_replacements
        ):
            raise ValueError(
                "KoreanQuotedInsertionGroupClaim continuation replacements must be non-empty"
            )

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets if self.target_set is not None else (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable() if self.target_set else None,
            "insertions": [insertion.to_jsonable() for insertion in self.insertions],
            "continuation_replacements": [
                replacement.to_jsonable()
                for replacement in self.continuation_replacements
            ],
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanArticleReplacementClaim:
    """Typed claim for one flat whole-article replacement.

    This is deliberately narrower than the Korean ``다음과 같이 한다``
    construction in general.  The source parser owns only a complete article
    body whose opening article reference is explicit; replay additionally
    requires that both observed article nodes have no structured descendants.
    Paragraph/item-bearing article replacements therefore remain a typed
    residual instead of being flattened into text.
    """

    target: KoreanQuotedTarget
    replacement_text: str
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.article_replacement.flat.v1"

    def __post_init__(self) -> None:
        if not self.replacement_text:
            raise ValueError("KoreanArticleReplacementClaim.replacement_text is required")
        if not self.clause_text:
            raise ValueError("KoreanArticleReplacementClaim.clause_text is required")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanArticleReplacementClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [self.target.to_jsonable()],
            "replacement_text": self.replacement_text,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanArticleReplacementGroupClaim:
    """Typed claim for a finite coordinated bare-article replacement list."""

    target: KoreanQuotedTarget
    target_set: KoreanQuotedTargetSet
    replacement_texts: tuple[str, ...]
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.article_replacement.group.v1"

    def __post_init__(self) -> None:
        if not self.clause_text:
            raise ValueError("KoreanArticleReplacementGroupClaim.clause_text is required")
        if len(self.target_set.targets) < 2:
            raise ValueError("KoreanArticleReplacementGroupClaim requires at least two targets")
        if self.target not in self.target_set.targets:
            raise ValueError("KoreanArticleReplacementGroupClaim.target must be in target_set")
        if len(self.replacement_texts) != len(self.target_set.targets):
            raise ValueError("KoreanArticleReplacementGroupClaim payload count must match targets")
        if any(
            target.paragraph is not None
            or target.item is not None
            or target.subitem is not None
            for target in self.target_set.targets
        ):
            raise ValueError("KoreanArticleReplacementGroupClaim targets must be bare articles")
        if any(not text for text in self.replacement_texts):
            raise ValueError("KoreanArticleReplacementGroupClaim payloads are required")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanArticleReplacementGroupClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable(),
            "replacement_texts": list(self.replacement_texts),
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanArticleInsertionClaim:
    """Typed claim for one flat whole-article insertion.

    Only an explicitly named bare article whose source body starts with the
    same article reference is admitted.  Structured paragraph/item bodies are
    retained as residuals until a child-owning grammar exists.
    """

    target: KoreanQuotedTarget
    insertion_text: str
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.article_insertion.flat.v1"

    def __post_init__(self) -> None:
        if not self.insertion_text:
            raise ValueError("KoreanArticleInsertionClaim.insertion_text is required")
        if not self.clause_text:
            raise ValueError("KoreanArticleInsertionClaim.clause_text is required")
        if (
            self.target.paragraph is not None
            or self.target.item is not None
            or self.target.subitem is not None
        ):
            raise ValueError("KoreanArticleInsertionClaim target must be a bare article")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanArticleInsertionClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [self.target.to_jsonable()],
            "insertion_text": self.insertion_text,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanArticleInsertionGroupClaim:
    """Typed claim for a finite coordinated bare-article insertion list.

    ``COORDINATED_EACH`` preserves the older plural-header form that omits
    ``각각`` while still carrying one exact source body per article.
    """

    target: KoreanQuotedTarget
    target_set: KoreanQuotedTargetSet
    insertion_texts: tuple[str, ...]
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.article_insertion.group.v1"

    def __post_init__(self) -> None:
        if not self.clause_text:
            raise ValueError("KoreanArticleInsertionGroupClaim.clause_text is required")
        if len(self.target_set.targets) < 2:
            raise ValueError("KoreanArticleInsertionGroupClaim requires at least two targets")
        if self.target not in self.target_set.targets:
            raise ValueError("KoreanArticleInsertionGroupClaim.target must be in target_set")
        if len(self.insertion_texts) != len(self.target_set.targets):
            raise ValueError("KoreanArticleInsertionGroupClaim payload count must match targets")
        if any(
            target.paragraph is not None
            or target.item is not None
            or target.subitem is not None
            for target in self.target_set.targets
        ):
            raise ValueError("KoreanArticleInsertionGroupClaim targets must be bare articles")
        if any(not text for text in self.insertion_texts):
            raise ValueError("KoreanArticleInsertionGroupClaim payloads are required")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanArticleInsertionGroupClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable(),
            "insertion_texts": list(self.insertion_texts),
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanArticleRepealClaim:
    """Typed claim for one bare whole-article repeal clause.

    The parser admits one bare article, a finite coordinated list of bare
    articles marked ``각각``, or a bounded numeric article range marked
    ``각각``.  Mixed article/child lists, paragraph or item targets, and
    replacement bodies remain residuals.  A consolidated
    snapshot may retain an editorial repeal tombstone; replay treats that
    marker as occupancy evidence and compares the effective state after
    removing the article node(s).
    """

    target: KoreanQuotedTarget
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.article_repeal.v1"
    target_set: KoreanQuotedTargetSet | None = None

    def __post_init__(self) -> None:
        if not self.clause_text:
            raise ValueError("KoreanArticleRepealClaim.clause_text is required")
        if (
            self.target.paragraph is not None
            or self.target.item is not None
            or self.target.subitem is not None
        ):
            raise ValueError("KoreanArticleRepealClaim target must be a bare article")
        if self.target_set is not None:
            if self.target not in self.target_set.targets:
                raise ValueError("KoreanArticleRepealClaim.target must be in target_set")
            if any(
                target.paragraph is not None
                or target.item is not None
                or target.subitem is not None
                for target in self.target_set.targets
            ):
                raise ValueError("KoreanArticleRepealClaim target_set must contain bare articles")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanArticleRepealClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets if self.target_set is not None else (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable() if self.target_set else None,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanScopedRepealClaim:
    """Typed claim for one child-level repeal clause.

    The admitted production is one explicitly addressed paragraph, item, or
    subitem followed by ``을/를 삭제한다``.  A finite coordinated list of
    same-parent children marked ``각각`` and a bounded numeric range of such
    children are also admitted.  ``동조`` and ``같은 조`` shorthand are
    admitted only when a typed nearby article antecedent resolves through the
    same context seam as scoped insertion.  Mixed article/child lists and
    ``삭제하고`` continuations remain residuals; a child repeal must never be
    narrowed from a larger source target.
    """

    target: KoreanQuotedTarget
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.scoped_repeal.v1"
    target_set: KoreanQuotedTargetSet | None = None

    def __post_init__(self) -> None:
        if not self.clause_text:
            raise ValueError("KoreanScopedRepealClaim.clause_text is required")
        if (
            self.target.paragraph is None
            and self.target.item is None
            and self.target.subitem is None
        ):
            raise ValueError("KoreanScopedRepealClaim target must name a child")
        if self.target_set is not None:
            if self.target not in self.target_set.targets:
                raise ValueError("KoreanScopedRepealClaim.target must be in target_set")
            if any(
                target.paragraph is None
                and target.item is None
                and target.subitem is None
                for target in self.target_set.targets
            ):
                raise ValueError("KoreanScopedRepealClaim target_set must contain children")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanScopedRepealClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets if self.target_set is not None else (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable() if self.target_set else None,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanScopedReplacementClaim:
    """Typed claim for one flat paragraph/item replacement.

    The source body must begin with the explicitly addressed child ordinal and
    contain no nested child-marker family.  A structured child body is kept as
    a residual instead of being flattened into the parent node.
    """

    target: KoreanQuotedTarget
    replacement_text: str
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.scoped_replacement.flat.v1"

    def __post_init__(self) -> None:
        if not self.replacement_text:
            raise ValueError("KoreanScopedReplacementClaim.replacement_text is required")
        if not self.clause_text:
            raise ValueError("KoreanScopedReplacementClaim.clause_text is required")
        if (
            self.target.paragraph is None
            and self.target.item is None
            and self.target.subitem is None
        ):
            raise ValueError("KoreanScopedReplacementClaim target must name a child")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanScopedReplacementClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [self.target.to_jsonable()],
            "replacement_text": self.replacement_text,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanScopedReplacementGroupClaim:
    """Typed claim for a finite same-parent child replacement set.

    The header names each child explicitly (for example ``제35조제1항 및
    제2항을 각각 다음과 같이 한다``).  The body scanner carries one exact
    child payload per target and rejects missing, nested, or mismatched
    markers instead of flattening the group into one parent replacement.  The
    ``ALL_CHILDREN`` distribution is the bounded ``각호`` production: its
    sequential item markers are expanded into the same child-level carrier.
    Explicit lists still require two or more targets; an all-children source
    may validly contain one item.
    """

    target: KoreanQuotedTarget
    target_set: KoreanQuotedTargetSet
    replacement_texts: tuple[str, ...]
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.scoped_replacement.group.v1"

    def __post_init__(self) -> None:
        if not self.clause_text:
            raise ValueError("KoreanScopedReplacementGroupClaim.clause_text is required")
        if (
            len(self.target_set.targets) < 2
            and self.target_set.distribution is not KoreanTargetDistribution.ALL_CHILDREN
        ):
            raise ValueError(
                "KoreanScopedReplacementGroupClaim requires at least two explicit targets"
            )
        if self.target not in self.target_set.targets:
            raise ValueError("KoreanScopedReplacementGroupClaim.target must be in target_set")
        if len(self.replacement_texts) != len(self.target_set.targets):
            raise ValueError("KoreanScopedReplacementGroupClaim payload count must match targets")
        if any(not text for text in self.replacement_texts):
            raise ValueError("KoreanScopedReplacementGroupClaim payloads are required")
        first = self.target_set.targets[0]
        first_depth = sum(value is not None for value in (first.paragraph, first.item, first.subitem))
        for candidate in self.target_set.targets:
            if (
                candidate.article != first.article
                or candidate.article_variant != first.article_variant
                or sum(value is not None for value in (candidate.paragraph, candidate.item, candidate.subitem))
                != first_depth
            ):
                raise ValueError("KoreanScopedReplacementGroupClaim targets must share one parent")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanScopedReplacementGroupClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable(),
            "replacement_texts": list(self.replacement_texts),
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanScopedInsertionClaim:
    """Typed claim for one flat paragraph/item insertion.

    The source must name the parent and exactly one new child ordinal.  Range
    insertions, ``동조`` shorthand, and structured child bodies remain typed
    residuals; an absent pre-state target is part of the replay proof.
    """

    target: KoreanQuotedTarget
    insertion_text: str
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.scoped_insertion.flat.v1"

    def __post_init__(self) -> None:
        if not self.insertion_text:
            raise ValueError("KoreanScopedInsertionClaim.insertion_text is required")
        if not self.clause_text:
            raise ValueError("KoreanScopedInsertionClaim.clause_text is required")
        if (
            self.target.paragraph is None
            and self.target.item is None
            and self.target.subitem is None
        ):
            raise ValueError("KoreanScopedInsertionClaim target must name a child")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanScopedInsertionClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return (self.target,)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [self.target.to_jsonable()],
            "insertion_text": self.insertion_text,
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True, slots=True)
class KoreanScopedInsertionGroupClaim:
    """Typed claim for a bounded same-parent child insertion range.

    Korean amendment text can introduce several consecutive paragraphs/items
    with one header such as ``제14조에 제2항 내지 제4항을 ... 신설한다``.
    The range scanner splits the source body at the typed child ordinals and
    carries one payload per exact target.  A missing marker, nested child, or
    non-contiguous range remains a residual rather than being flattened.
    """

    target: KoreanQuotedTarget
    target_set: KoreanQuotedTargetSet
    insertion_texts: tuple[str, ...]
    clause_text: str
    source_span: tuple[int, int]
    rule_id: str = "kr.replay.scoped_insertion.range.v1"

    def __post_init__(self) -> None:
        if not self.clause_text:
            raise ValueError("KoreanScopedInsertionGroupClaim.clause_text is required")
        if len(self.target_set.targets) < 2:
            raise ValueError("KoreanScopedInsertionGroupClaim requires at least two targets")
        if self.target not in self.target_set.targets:
            raise ValueError("KoreanScopedInsertionGroupClaim.target must be in target_set")
        if len(self.insertion_texts) != len(self.target_set.targets):
            raise ValueError("KoreanScopedInsertionGroupClaim payload count must match targets")
        if any(not text for text in self.insertion_texts):
            raise ValueError("KoreanScopedInsertionGroupClaim payloads are required")
        first = self.target_set.targets[0]
        first_depth = sum(value is not None for value in (first.paragraph, first.item, first.subitem))
        for candidate in self.target_set.targets:
            if (
                candidate.article != first.article
                or candidate.article_variant != first.article_variant
                or sum(value is not None for value in (candidate.paragraph, candidate.item, candidate.subitem))
                != first_depth
            ):
                raise ValueError("KoreanScopedInsertionGroupClaim targets must share one parent")
        start, end = self.source_span
        if start < 0 or end <= start:
            raise ValueError("KoreanScopedInsertionGroupClaim.source_span must be non-empty")

    @property
    def targets(self) -> tuple[KoreanQuotedTarget, ...]:
        return self.target_set.targets

    def to_jsonable(self) -> dict[str, object]:
        return {
            "target": self.target.to_jsonable(),
            "targets": [target.to_jsonable() for target in self.targets],
            "target_set": self.target_set.to_jsonable(),
            "insertion_texts": list(self.insertion_texts),
            "clause_text": self.clause_text,
            "source_span": list(self.source_span),
            "rule_id": self.rule_id,
        }


KoreanReplayClaim = (
    KoreanQuotedReplacementClaim
    | KoreanQuotedDeletionClaim
    | KoreanQuotedInsertionClaim
    | KoreanQuotedInsertionGroupClaim
    | KoreanArticleReplacementClaim
    | KoreanArticleReplacementGroupClaim
    | KoreanArticleInsertionClaim
    | KoreanArticleInsertionGroupClaim
    | KoreanArticleRepealClaim
    | KoreanScopedRepealClaim
    | KoreanScopedReplacementClaim
    | KoreanScopedReplacementGroupClaim
    | KoreanScopedInsertionClaim
    | KoreanScopedInsertionGroupClaim
)


@dataclass(frozen=True, slots=True)
class KoreanReplayParseResult:
    """Total parser result: either one typed claim or typed residuals."""

    claim: KoreanReplayClaim | None
    findings: tuple[KoreanReplayFinding, ...] = ()

    @property
    def blocking(self) -> bool:
        return any(finding.blocking for finding in self.findings)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "claim": self.claim.to_jsonable() if self.claim else None,
            "findings": [finding.to_jsonable() for finding in self.findings],
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class KoreanReplayBatchParseResult:
    """Total parse account for every supported quoted clause in one act.

    A Legalize ``개정문`` often contains several independent quoted clauses
    plus unrelated insert/delete/renumber instructions.  The batch result
    keeps each typed claim while retaining one blocking residual whenever the
    amendment contains unsupported operative material.  Claims are therefore
    useful for target-level replay diagnostics but never silently promote the
    whole act to replay authority.
    """

    claims: tuple[KoreanReplayClaim, ...]
    findings: tuple[KoreanReplayFinding, ...] = ()

    @property
    def blocking(self) -> bool:
        return any(finding.blocking for finding in self.findings)

    def to_jsonable(self) -> dict[str, object]:
        return {
            "claims": [claim.to_jsonable() for claim in self.claims],
            "findings": [finding.to_jsonable() for finding in self.findings],
            "blocking": self.blocking,
        }


@dataclass(frozen=True, slots=True)
class _TargetOccurrence:
    start: int
    target_text: str
    end: int
    target_set: KoreanQuotedTargetSet | None = None
    payload_texts: tuple[str, ...] = ()
    family: str = "quoted_replacement"
    resolved_target: KoreanQuotedTarget | None = None


@dataclass(frozen=True, slots=True)
class _ParsedQuotedOccurrence:
    """One canonical clause parse with its source end boundary."""

    claim: KoreanReplayClaim | None
    end: int
    finding: KoreanReplayFinding | None = None


def _finding(code: str, message: str, *, snippet: str = "", blocking: bool = True) -> KoreanReplayFinding:
    return KoreanReplayFinding(code=code, message=message, source_snippet=snippet[:400], blocking=blocking)


def _residual_prefilter_snippet(
    amendment_text: str,
    prefilter: re.Pattern[str] | PrefilteredPattern,
    covered_occurrences: tuple[_TargetOccurrence, ...],
) -> str:
    """Point a residual finding at its first uncovered classifier span.

    Classifier regexes are routing/evidence only; typed occurrences remain the
    sole replay authority.  When a prefilter count exceeds the typed coverage,
    retaining the amendment's first 400 characters is usually useless because
    the unsupported clause may occur much later in a composite act.  Select a
    bounded context around the first prefilter match not covered by a typed
    occurrence, preserving a source witness without interpreting the surface
    match.  The short fallback is retained for overlapping classifier spans
    whose ownership cannot be separated by this accounting layer.
    """

    covered_spans = tuple(
        (occurrence.start, occurrence.end) for occurrence in covered_occurrences
    )
    for match in prefilter.finditer(amendment_text):
        if any(start <= match.start() < end for start, end in covered_spans):
            continue
        start = max(0, match.start() - 80)
        end = min(len(amendment_text), max(match.end() + 80, start + 300))
        return amendment_text[start : min(end, start + 400)]
    return amendment_text[:400]


def _scan_quote(
    text: str,
    cursor: int,
    *,
    closing_follow: tuple[str, ...],
) -> tuple[str, int] | None:
    """Scan one quoted span, choosing its structural particle boundary.

    Korean amendment text commonly nests straight quotes inside a quoted
    replacement (for example ``"의료법(이하 "법"이라 한다)"을``).  The
    first quote is therefore not necessarily the closing delimiter.  The
    source grammar owns the boundary by requiring the old-text particle
    (``을``/``를``) or the new-text particle (``으로``/``로``) immediately
    after the selected delimiter.  An unrecognised boundary remains a typed
    residual rather than being guessed.
    """

    if cursor >= len(text):
        return None
    opener = text[cursor]
    closer = {"\"": "\"", "“": "”"}.get(opener)
    if closer is None:
        return None
    search = cursor + 1
    limit = cursor + 402
    while search < len(text) and search < limit:
        end = text.find(closer, search, limit)
        if end < 0:
            return None
        after = _skip_space(text, end + 1)
        if any(text.startswith(prefix, after) for prefix in closing_follow):
            value = text[cursor + 1 : end]
            if value:
                return value, end + 1
        search = end + 1
    return None


def _skip_space(text: str, cursor: int) -> int:
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    return cursor


def _consume_particle(text: str, cursor: int) -> int | None:
    cursor = _skip_space(text, cursor)
    for particle in ("으로", "로"):
        if text.startswith(particle, cursor):
            return _skip_space(text, cursor + len(particle))
    return None


def _digits(text: str, cursor: int, limit: int) -> tuple[str, int] | None:
    start = cursor
    while cursor < len(text) and text[cursor].isdigit() and cursor - start < limit:
        cursor += 1
    if cursor == start:
        return None
    return text[start:cursor], cursor


_CIRCLED_OMISSION_LABELS = frozenset(
    "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
)


def _scan_omission_label(text: str, cursor: int) -> int | None:
    """Scan one editorial omission label without assigning legal meaning."""

    cursor = _skip_space(text, cursor)
    if cursor >= len(text):
        return None
    if text[cursor] == "<":
        end = text.find(">", cursor + 1, cursor + 8)
        if end > cursor + 1 and text[cursor + 1 : end].isdigit():
            return end + 1
        return None
    if text[cursor] in _CIRCLED_OMISSION_LABELS:
        return cursor + 1
    if text.startswith("제", cursor):
        article = _digits(text, cursor + 1, 4)
        if article is None:
            return None
        cursor = article[1]
        if text.startswith("의", cursor):
            variant = _digits(text, cursor + 1, 2)
            if variant is None:
                return None
            cursor = variant[1]
        if text.startswith("조", cursor):
            return cursor + 1
    return None


def _consume_editorial_omission_unit(text: str, cursor: int) -> int | None:
    """Consume one ``... 생략`` unit from the source-language tail."""

    def consume_marker(position: int) -> int | None:
        for marker in ("생략", "<생략>"):
            if text.startswith(marker, position):
                return position + len(marker)
        return None

    cursor = _skip_space(text, cursor)
    for prefix in ("본문", "단서"):
        if text.startswith(prefix, cursor):
            end = _skip_space(text, cursor + len(prefix))
            marker_end = consume_marker(end)
            if marker_end is not None:
                return marker_end
    first = _scan_omission_label(text, cursor)
    if first is None:
        return None
    cursor = _skip_space(text, first)
    marker_end = consume_marker(cursor)
    if marker_end is not None:
        return marker_end
    connector = ""
    for candidate in ("부터", "내지", "및"):
        if text.startswith(candidate, cursor):
            connector = candidate
            break
    if not connector:
        return None
    second = _scan_omission_label(text, _skip_space(text, cursor + len(connector)))
    if second is None:
        return None
    cursor = _skip_space(text, second)
    if connector in {"부터", "내지"} and text.startswith("까지", cursor):
        cursor = _skip_space(text, cursor + len("까지"))
    marker_end = consume_marker(cursor)
    if marker_end is not None:
        return marker_end
    return None


def _is_editorial_omission_tail(text: str) -> bool:
    """Recognize a complete omission-only tail; reject mixed operative text."""

    cursor = _skip_space(text, 0)
    consumed = False
    while cursor < len(text):
        end = _consume_editorial_omission_unit(text, cursor)
        if end is None:
            return False
        consumed = True
        cursor = _skip_space(text, end)
    return consumed


def _is_full_editorial_omission(text: str) -> bool:
    """Recognize the exact source marker for a deliberately omitted body."""

    normalized = " ".join(text.split())
    return normalized in {
        "법령 본문과 동일하여 제개정문을 생략합니다.",
        "법령 본문과 동일하여 제·개정문을 생략합니다.",
    }


def _parse_target(target_text: str) -> KoreanQuotedTarget | None:
    """Parse a target reference without using raw text as replay authority."""

    cursor = 0
    if not target_text.startswith("제", cursor):
        return None
    cursor += 1
    article = _digits(target_text, cursor, 4)
    if article is None:
        return None
    article_value, cursor = article
    article_variant = ""
    if target_text.startswith("의", cursor):
        cursor += 1
        variant = _digits(target_text, cursor, 2)
        if variant is None:
            return None
        article_variant, cursor = variant
    if not target_text.startswith("조", cursor):
        return None
    cursor += 1
    if not article_variant and target_text.startswith("의", cursor):
        cursor += 1
        variant = _digits(target_text, cursor, 2)
        if variant is None:
            return None
        article_variant, cursor = variant
    components: dict[str, str] = {}
    order = {"항": 1, "호": 2, "목": 3}
    last_order = 0
    while cursor < len(target_text):
        if not target_text.startswith("제", cursor):
            return None
        cursor += 1
        number = _digits(target_text, cursor, 3)
        if number is None:
            return None
        value, cursor = number
        suffix = next((candidate for candidate in ("항", "호", "목") if target_text.startswith(candidate, cursor)), None)
        if suffix is None or order[suffix] <= last_order:
            return None
        cursor += 1
        if target_text.startswith("의", cursor):
            cursor += 1
            variant = _digits(target_text, cursor, 2)
            if variant is None:
                return None
            value = f"{value}의{variant[0]}"
            cursor = variant[1]
        components[suffix] = value
        last_order = order[suffix]
    return KoreanQuotedTarget(
        article=article_value,
        article_variant=article_variant,
        paragraph=components.get("항"),
        item=components.get("호"),
        subitem=components.get("목"),
    )


def _scan_target_prefix(text: str, start: int) -> tuple[str, int] | None:
    """Find one typed ``제...조... 중`` prefix beginning at ``start``."""

    cursor = start
    while cursor < len(text) and text[cursor] != "조":
        cursor += 1
    if cursor >= len(text):
        return None
    cursor += 1
    if text.startswith("의", cursor):
        cursor += 1
        variant = _digits(text, cursor, 2)
        if variant is None:
            return None
        cursor = variant[1]
    # Optional numbered components follow the article.  The parser itself
    # validates order and suffixes; this scanner only finds the boundary.
    while text.startswith("제", cursor):
        component_start = cursor
        cursor += 1
        digits = _digits(text, cursor, 3)
        if digits is None:
            return None
        cursor = digits[1]
        suffix = next((candidate for candidate in ("항", "호", "목") if text.startswith(candidate, cursor)), None)
        if suffix is None:
            return None
        cursor += 1
        if text.startswith("의", cursor):
            cursor += 1
            variant = _digits(text, cursor, 2)
            if variant is None:
                return None
            cursor = variant[1]
        if cursor == component_start:
            return None
    target_text = text[start:cursor]
    cursor = _skip_space(text, cursor)
    if not text.startswith("중", cursor):
        return None
    cursor = _skip_space(text, cursor + 1)
    return target_text, cursor


def _scan_target_reference(text: str, start: int) -> tuple[str, int] | None:
    """Scan one target reference without requiring the terminal ``중``."""

    article_reference = _scan_article_reference(text, start)
    if article_reference is None:
        return None
    _article_text, cursor = article_reference
    while text.startswith("제", cursor):
        cursor += 1
        digits = _digits(text, cursor, 3)
        if digits is None:
            return None
        cursor = digits[1]
        suffix = next(
            (candidate for candidate in ("항", "호", "목") if text.startswith(candidate, cursor)),
            None,
        )
        if suffix is None:
            return None
        cursor += len(suffix)
        if text.startswith("의", cursor):
            cursor += 1
            variant = _digits(text, cursor, 2)
            if variant is None:
                return None
            cursor = variant[1]
    return text[start:cursor], cursor


def _scan_article_reference(text: str, start: int) -> tuple[str, int] | None:
    """Scan one article reference, stopping before a title facet.

    ``_scan_target_reference`` continues into paragraph/item components.  A
    title substitution instead ends at ``조`` (or an article variant), so it
    needs this smaller typed scanner to distinguish ``제25조의 제목`` from an
    incomplete article variant such as ``제25조의2``.
    """

    cursor = start
    if not text.startswith("제", cursor):
        return None
    cursor += 1
    article = _digits(text, cursor, 4)
    if article is None:
        return None
    cursor = article[1]
    if text.startswith("의", cursor):
        variant = _digits(text, cursor + 1, 2)
        if variant is not None:
            cursor = variant[1]
    if not text.startswith("조", cursor):
        return None
    cursor += 1
    if text.startswith("의", cursor):
        variant = _digits(text, cursor + 1, 2)
        if variant is not None:
            cursor = variant[1]
    return text[start:cursor], cursor


def _heading_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan typed article-title substitution clauses.

    The title facet is deliberately separate from body ``중`` clauses.  It
    owns only an article reference followed by ``의 제목`` and one quoted
    old/new pair; malformed or table/annex title text remains a residual.
    """

    occurrences: list[_TargetOccurrence] = []
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        article_reference = _scan_article_reference(amendment_text, anchor.start())
        if article_reference is None:
            continue
        target_text, cursor = article_reference
        cursor = _skip_space(amendment_text, cursor)
        if not amendment_text.startswith("의", cursor):
            continue
        cursor = _skip_space(amendment_text, cursor + len("의"))
        if not amendment_text.startswith("제목", cursor):
            continue
        cursor = _skip_space(amendment_text, cursor + len("제목"))
        if amendment_text.startswith("중", cursor):
            cursor = _skip_space(amendment_text, cursor + len("중"))
        old = _scan_quote(amendment_text, cursor, closing_follow=("을", "를"))
        if old is None:
            continue
        _old_text, cursor = old
        cursor = _skip_space(amendment_text, cursor)
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        new = _scan_quote(amendment_text, cursor, closing_follow=("으로", "로"))
        if new is None:
            continue
        _new_text, cursor = new
        particle_end = _consume_particle(amendment_text, cursor)
        if particle_end is None:
            continue
        cursor = particle_end
        if amendment_text.startswith("한다", cursor):
            end = cursor + len("한다")
            if end < len(amendment_text) and amendment_text[end] == ".":
                end += 1
        elif amendment_text.startswith(("하고", "하며"), cursor):
            end = cursor
        else:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=anchor.start(),
                target_text=target_text,
                end=end,
                family="heading_replacement",
            )
        )
    return tuple(occurrences)


def _article_operation_header(
    amendment_text: str,
    start: int,
) -> tuple[str, int, int] | None:
    """Scan the typed header of ``제N조를 다음과 같이 한다``.

    The returned values are ``(article_reference, body_start, header_end)``.
    Only the exact whole-article replacement production is admitted here;
    ``신설`` and paragraph/item targets remain outside this family.
    """

    article_reference = _scan_article_reference(amendment_text, start)
    if article_reference is None:
        return None
    target_text, cursor = article_reference
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("다음과", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("다음과"))
    if not amendment_text.startswith("같이", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("한다", cursor):
        return None
    cursor += len("한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    body_start = _skip_space(amendment_text, cursor)
    return target_text, body_start, cursor


def _article_insertion_header(
    amendment_text: str,
    start: int,
) -> tuple[str, int, int] | None:
    """Scan ``제N조를 (다음과 같이) 신설한다`` for a bare article."""

    article_reference = _scan_article_reference(amendment_text, start)
    if article_reference is None:
        return None
    target_text, cursor = article_reference
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if amendment_text.startswith("다음과", cursor):
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("신설한다", cursor):
        return None
    cursor += len("신설한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return target_text, _skip_space(amendment_text, cursor), cursor


@dataclass(frozen=True, slots=True)
class _ArticleInsertionGroupHeader:
    """Typed header for a finite coordinated bare-article insertion list."""

    target_text: str
    targets: tuple[KoreanQuotedTarget, ...]
    body_start: int
    header_end: int
    distribution: KoreanTargetDistribution


@dataclass(frozen=True, slots=True)
class _ArticleRangeGroupHeader:
    """Typed header for a bounded numeric article range.

    The range is source-owned only when it is explicit, bare, and marked
    ``각각``.  Payload splitting is performed separately and requires one
    exact article opener per expanded target.
    """

    target_text: str
    targets: tuple[KoreanQuotedTarget, ...]
    body_start: int
    header_end: int


def _article_range_group_header(
    amendment_text: str,
    start: int,
    *,
    insertion: bool,
) -> _ArticleRangeGroupHeader | None:
    """Scan one explicit ``제N조부터 제M조까지 각각 ...`` header."""

    first_reference = _scan_article_reference(amendment_text, start)
    if first_reference is None:
        return None
    first_text, cursor = first_reference
    first_target = _parse_target(first_text)
    if first_target is None or any(
        value is not None
        for value in (first_target.paragraph, first_target.item, first_target.subitem)
    ):
        return None
    cursor = _skip_space(amendment_text, cursor)
    connector = next(
        (
            candidate
            for candidate in ("부터", "내지")
            if amendment_text.startswith(candidate, cursor)
        ),
        None,
    )
    if connector is None:
        return None
    cursor = _skip_space(amendment_text, cursor + len(connector))
    last_reference = _scan_article_reference(amendment_text, cursor)
    if last_reference is None:
        return None
    last_text, cursor = last_reference
    last_target = _parse_target(last_text)
    if last_target is None:
        return None
    targets = _expand_article_numeric_range(first_target, last_target)
    if targets is None or len(targets) < 2:
        return None
    cursor = _skip_space(amendment_text, cursor)
    if amendment_text.startswith("까지", cursor):
        cursor = _skip_space(amendment_text, cursor + len("까지"))
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("각각", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("각각"))
    if not amendment_text.startswith("다음과", cursor):
        if insertion:
            # ``제N조부터 제M조까지를 각각 신설한다`` is a valid compact
            # form; replacement bodies always carry ``다음과 같이``.
            if not amendment_text.startswith("신설한다", cursor):
                return None
        else:
            return None
    else:
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("같이"))
        if insertion:
            if not amendment_text.startswith("신설한다", cursor):
                return None
        elif not amendment_text.startswith("한다", cursor):
            return None
    cursor += len("신설한다" if insertion else "한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return _ArticleRangeGroupHeader(
        target_text=amendment_text[start : last_reference[1]],
        targets=targets,
        body_start=_skip_space(amendment_text, cursor),
        header_end=cursor,
    )


def _article_insertion_range_header_starts(text: str) -> tuple[int, ...]:
    """Return starts whose article insertion range header is typed."""

    starts: set[int] = set()
    for match in _ARTICLE_INSERTION_RANGE_PREFILTER_RE.finditer(text):
        if _article_range_group_header(text, match.start(), insertion=True) is not None:
            starts.add(match.start())
    return tuple(sorted(starts))


def _article_replacement_range_header_starts(text: str) -> tuple[int, ...]:
    """Return starts whose article replacement range header is typed."""

    starts: set[int] = set()
    for match in _ARTICLE_REPLACEMENT_RANGE_PREFILTER_RE.finditer(text):
        if _article_range_group_header(text, match.start(), insertion=False) is not None:
            starts.add(match.start())
    return tuple(sorted(starts))


def _article_insertion_group_header(
    amendment_text: str,
    start: int,
) -> _ArticleInsertionGroupHeader | None:
    """Scan coordinated bare-article insertion bodies.

    The ordinary source form carries ``각각``.  Older Gazette drafting also
    uses a plural target followed directly by ``다음과 같이 신설한다``;
    that form is admitted only when the later body splitter finds one exact
    article opener per target.  The distinction remains typed in the target
    distribution so replay never has to infer whether the source wrote the
    distribution marker.
    """

    first_reference = _scan_article_reference(amendment_text, start)
    if first_reference is None:
        return None
    first_text, cursor = first_reference
    first_target = _parse_target(first_text)
    if first_target is None or any(
        value is not None
        for value in (first_target.paragraph, first_target.item, first_target.subitem)
    ):
        return None
    targets = [first_target]
    cursor = _skip_space(amendment_text, cursor)
    while True:
        separator = next(
            (
                candidate
                for candidate in ("및", ",", "·", "ㆍ")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if separator is None:
            break
        cursor = _skip_space(amendment_text, cursor + len(separator))
        reference = _scan_article_reference(amendment_text, cursor)
        if reference is None:
            return None
        target_text, cursor = reference
        target = _parse_target(target_text)
        if target is None or any(
            value is not None for value in (target.paragraph, target.item, target.subitem)
        ):
            return None
        targets.append(target)
        cursor = _skip_space(amendment_text, cursor)
    if len(targets) < 2 or len(set(targets)) != len(targets):
        return None
    target_list_end = cursor
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    distribution = KoreanTargetDistribution.COORDINATED_EACH
    if amendment_text.startswith("각각", cursor):
        distribution = KoreanTargetDistribution.EXPLICIT_EACH
        cursor = _skip_space(amendment_text, cursor + len("각각"))
    if amendment_text.startswith("다음과", cursor):
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("신설한다", cursor):
        return None
    cursor += len("신설한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return _ArticleInsertionGroupHeader(
        target_text=amendment_text[start:target_list_end],
        targets=tuple(targets),
        body_start=_skip_space(amendment_text, cursor),
        header_end=cursor,
        distribution=distribution,
    )


def _article_insertion_group_header_starts(text: str) -> tuple[int, ...]:
    """Return prefiltered starts whose article group header is typed."""

    starts: set[int] = set()
    for match in _ARTICLE_INSERTION_GROUP_PREFILTER_RE.finditer(text):
        if _article_insertion_group_header(text, match.start()) is not None:
            starts.add(match.start())
            continue
        cursor = match.start()
        while cursor < match.end():
            candidate = text.find("제", cursor, match.end())
            if candidate < 0:
                break
            if _article_insertion_group_header(text, candidate) is not None:
                starts.add(candidate)
            cursor = candidate + 1
    return tuple(sorted(starts))


def _article_body_opener_end(text: str, target: KoreanQuotedTarget) -> int | None:
    """Return the end of a bare article opener in an inserted body."""

    cursor = _skip_space(text, 0)
    reference = _scan_article_reference(text, cursor)
    if reference is None:
        return None
    target_text, cursor = reference
    parsed = _parse_target(target_text)
    if parsed != target:
        return None
    if cursor < len(text) and not (text[cursor].isspace() or text[cursor] == "("):
        return None
    return cursor


def _article_paragraph_marker_positions(text: str) -> tuple[int, ...]:
    """Find paragraph ordinals at conservative article-body boundaries."""

    positions: list[int] = []
    for index, character in enumerate(text):
        if character not in _ARTICLE_PARAGRAPH_MARKERS:
            continue
        if index == 0 or text[index - 1].isspace() or text[index - 1] in ").":
            positions.append(index)
    return tuple(positions)


def _article_item_marker_positions(text: str) -> tuple[tuple[int, str], ...]:
    """Find conservative numeric item markers inside one typed paragraph."""

    positions: list[tuple[int, str]] = []
    index = 0
    while index < len(text):
        character = text[index]
        if not character.isdigit() or (index and not text[index - 1].isspace()):
            index += 1
            continue
        end = index
        while end < len(text) and end - index < 3 and text[end].isdigit():
            end += 1
        if end < len(text) and text[end] == ".":
            marker_end = end + 1
            if marker_end < len(text) and text[marker_end].isspace():
                positions.append((index, text[index:end]))
                index = marker_end
                continue
        index += 1
    return tuple(positions)


def _structured_article_payload(
    replacement_text: str,
    target: KoreanQuotedTarget,
) -> IRNode | None:
    """Parse a bounded paragraph-only whole-article replacement payload.

    The source body owns one article heading followed by explicitly marked
    paragraphs.  Paragraph prose (including any unmodelled item notation) is
    retained as the paragraph node's witness text; this parser does not infer
    item structure from digits or punctuation.  Bodies without a typed
    paragraph marker remain in the existing residual lane.
    """

    opener_end = _article_body_opener_end(replacement_text, target)
    if opener_end is None:
        return None
    marker_positions = _article_paragraph_marker_positions(replacement_text)
    marker_positions = tuple(position for position in marker_positions if position >= opener_end)
    if not marker_positions:
        remainder = replacement_text[opener_end:]
        item_markers = _article_item_marker_positions(remainder)
        if not item_markers:
            return None
        expected_labels = tuple(str(index + 1) for index in range(len(item_markers)))
        if tuple(label for _position, label in item_markers) != expected_labels:
            return None
        first_item_position = item_markers[0][0]
        heading = replacement_text[: opener_end + first_item_position].strip()
        if not heading:
            return None
        items: list[IRNode] = []
        for index, (item_position, item_label) in enumerate(item_markers):
            item_end = (
                item_markers[index + 1][0]
                if index + 1 < len(item_markers)
                else len(remainder)
            )
            item_text = remainder[item_position:item_end].strip()
            marker_end = item_text.find(".") + 1
            if marker_end <= 0 or not item_text[marker_end:].strip():
                return None
            if _has_nested_child_marker(item_text[marker_end:].lstrip()):
                return None
            items.append(
                IRNode(
                    kind=IRNodeKind.ITEM,
                    label=_canonical_label(item_label),
                    text=item_text,
                )
            )
        return IRNode(
            kind=IRNodeKind.SECTION,
            label=target.article_label,
            text=heading,
            children=tuple(items),
        )
    heading = replacement_text[: marker_positions[0]].strip()
    if not heading:
        return None
    paragraphs: list[IRNode] = []
    for index, marker_position in enumerate(marker_positions):
        label = str(_ARTICLE_PARAGRAPH_MARKER_ORDER.index(replacement_text[marker_position]) + 1)
        end = marker_positions[index + 1] if index + 1 < len(marker_positions) else len(replacement_text)
        paragraph_text = replacement_text[marker_position:end].strip()
        if not paragraph_text:
            return None
        item_markers = _article_item_marker_positions(paragraph_text[1:].lstrip())
        if item_markers:
            item_markers = tuple(
                (position + len(paragraph_text) - len(paragraph_text[1:].lstrip()), item_label)
                for position, item_label in item_markers
            )
            expected_labels = tuple(str(index + 1) for index in range(len(item_markers)))
            if tuple(item_label for _position, item_label in item_markers) != expected_labels:
                return None
            items: list[IRNode] = []
            item_start = item_markers[0][0]
            paragraph_lead = paragraph_text[:item_start].rstrip()
            if not paragraph_lead:
                return None
            for item_index, (item_position, item_label) in enumerate(item_markers):
                item_end = (
                    item_markers[item_index + 1][0]
                    if item_index + 1 < len(item_markers)
                    else len(paragraph_text)
                )
                item_text = paragraph_text[item_position:item_end].strip()
                marker_end = item_text.find(".") + 1
                if marker_end <= 0 or not item_text[marker_end:].strip():
                    return None
                if _has_nested_child_marker(item_text[marker_end:].lstrip()):
                    return None
                items.append(
                    IRNode(
                        kind=IRNodeKind.ITEM,
                        label=item_label,
                        text=item_text,
                    )
                )
            paragraphs.append(
                IRNode(
                    kind=IRNodeKind.PARAGRAPH,
                    label=label,
                    text=paragraph_lead,
                    children=tuple(items),
                )
            )
            continue
        if _has_nested_child_marker(paragraph_text[1:].lstrip()):
            return None
        paragraphs.append(
            IRNode(
                kind=IRNodeKind.PARAGRAPH,
                label=label,
                text=paragraph_text,
            )
        )
    return IRNode(
        kind=IRNodeKind.SECTION,
        label=target.article_label,
        text=heading,
        children=tuple(paragraphs),
    )


def _structured_scoped_payload(
    replacement_text: str,
    target: KoreanQuotedTarget,
) -> IRNode | None:
    """Parse one bounded child replacement/insertion with owned item children.

    A scoped amendment may replace a paragraph while carrying its complete
    numbered item list (``② ... 1. ... 2. ...``).  The flat child grammar must
    not absorb that list into paragraph text: doing so would hide descendants
    that the observed tree owns.  This parser therefore admits only the exact
    paragraph-plus-sequential-numeric-items shape already used by the article
    payload parser.  Nested subitems, tables, annexes, and non-sequential
    labels remain typed residuals.
    """

    body = replacement_text.strip()
    opener_end = _child_body_opener_end(body, target)
    if opener_end is None:
        return None
    if target.paragraph is None:
        # Item and subitem descendants need their own source grammar.  Never
        # reinterpret a nested marker as flat text at the lower granularity.
        return None

    remainder = body[opener_end:]
    item_markers = _article_item_marker_positions(remainder)
    if not item_markers:
        return None
    expected_labels = tuple(str(index + 1) for index in range(len(item_markers)))
    if tuple(label for _position, label in item_markers) != expected_labels:
        return None
    lead = body[: opener_end + item_markers[0][0]].rstrip()
    if not lead:
        return None
    items: list[IRNode] = []
    for index, (position, item_label) in enumerate(item_markers):
        item_end = item_markers[index + 1][0] if index + 1 < len(item_markers) else len(remainder)
        item_text = remainder[position:item_end].strip()
        marker_end = item_text.find(".") + 1
        if marker_end <= 0 or not item_text[marker_end:].strip():
            return None
        if _has_nested_child_marker(item_text[marker_end:].lstrip()):
            return None
        items.append(
            IRNode(
                kind=IRNodeKind.ITEM,
                label=_canonical_label(item_label),
                text=item_text,
            )
        )
    return IRNode(
        kind=IRNodeKind.PARAGRAPH,
        label=_canonical_label(target.paragraph),
        text=lead,
        children=tuple(items),
    )


def _find_article_body_marker(
    text: str,
    start: int,
    end: int,
    target: KoreanQuotedTarget,
) -> int | None:
    """Find the next exact bare-article body opener at a source boundary."""

    cursor = start
    while cursor < end:
        candidate = text.find("제", cursor, end)
        if candidate < 0:
            return None
        if candidate == start or text[candidate - 1].isspace():
            if _article_body_opener_end(text[candidate:end], target) is not None:
                return candidate
        cursor = candidate + 1
    return None


def _article_insertion_group_body_texts(
    text: str,
    start: int,
    end: int,
    targets: tuple[KoreanQuotedTarget, ...],
) -> tuple[str, ...] | None:
    """Split a coordinated article body at its exact article openers."""

    cursor = _skip_space(text, start)
    segments: list[str] = []
    for index, target in enumerate(targets):
        opener_end = _article_body_opener_end(text[cursor:end], target)
        if opener_end is None:
            return None
        if index + 1 < len(targets):
            next_marker = _find_article_body_marker(
                text,
                cursor + opener_end,
                end,
                targets[index + 1],
            )
            if next_marker is None:
                return None
            segment_end = next_marker
        else:
            segment_end = end
        segment = text[cursor:segment_end].strip()
        if not segment or _article_body_opener_end(segment, target) is None:
            return None
        segments.append(segment)
        cursor = _skip_space(text, segment_end)
    return tuple(segments)


def _is_child_operation_boundary(amendment_text: str, start: int) -> bool:
    """Recognize a typed child operation that ends an article body span.

    Whole-article scanners must stop before a later paragraph/item operation;
    otherwise a harmless circled marker anywhere in the act makes the earlier
    article body look structured.  Only complete operative suffixes qualify,
    so article references embedded in prose remain non-boundaries.
    """

    reference = _scan_target_reference(amendment_text, start)
    if reference is None:
        return False
    _target_text, cursor = reference
    cursor = _skip_space(amendment_text, cursor)
    if cursor < len(amendment_text) and amendment_text[cursor] == "중":
        cursor = _skip_space(amendment_text, cursor + 1)
        return cursor < len(amendment_text) and amendment_text[cursor] in "\"“"
    if amendment_text.startswith(("본문", "단서"), cursor):
        # ``제7조제4항 단서를 다음과 같이 한다`` is a typed child-level
        # source operation, but the proviso/body facet is not represented by
        # ``KoreanQuotedTarget`` yet.  Delimit the preceding child payload at
        # this owned source boundary; leave the facet operation as a blocking
        # residual rather than widening the paragraph mutation.
        facet = "본문" if amendment_text.startswith("본문", cursor) else "단서"
        cursor = _skip_space(amendment_text, cursor + len(facet))
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            return False
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("다음과", cursor):
            return False
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return False
        cursor = _skip_space(amendment_text, cursor + len("같이"))
        return any(
            amendment_text.startswith(ending, cursor)
            for ending in ("한다", "하고", "하며", "하되")
        )
    if cursor < len(amendment_text) and amendment_text[cursor] in "을를":
        cursor = _skip_space(amendment_text, cursor + 1)
        if amendment_text.startswith("삭제한다", cursor):
            return True
        if amendment_text.startswith("다음과", cursor):
            cursor = _skip_space(amendment_text, cursor + len("다음과"))
            if amendment_text.startswith("같이", cursor):
                cursor = _skip_space(amendment_text, cursor + len("같이"))
                return any(
                    amendment_text.startswith(ending, cursor)
                    for ending in ("한다", "하고", "하며", "하되")
                )
        if amendment_text.startswith("제", cursor):
            # Renumbering (``제N호를 제M호로 하고``) is an operative child
            # clause even though it does not carry a replacement body.
            replacement_reference = _scan_component_reference(amendment_text, cursor)
            if replacement_reference is None:
                return False
            _replacement_text, cursor = replacement_reference
            cursor = _skip_space(amendment_text, cursor)
            if cursor >= len(amendment_text) or amendment_text[cursor] not in "으로":
                return False
            cursor = _skip_space(amendment_text, cursor + 1)
            return any(
                amendment_text.startswith(ending, cursor)
                for ending in ("한다", "하고", "하며")
            )
    if amendment_text.startswith("에", cursor):
        cursor = _skip_space(amendment_text, cursor + 1)
        child = _scan_component_reference(amendment_text, cursor)
        if child is None:
            return False
        _child_text, cursor = child
        cursor = _skip_space(amendment_text, cursor)
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            return False
        cursor = _skip_space(amendment_text, cursor + 1)
        if amendment_text.startswith("다음과", cursor):
            cursor = _skip_space(amendment_text, cursor + len("다음과"))
            if not amendment_text.startswith("같이", cursor):
                return False
            cursor = _skip_space(amendment_text, cursor + len("같이"))
        return amendment_text.startswith("신설한다", cursor)
    return False


def _is_article_operation_boundary(amendment_text: str, start: int) -> bool:
    """Recognize a subsequent article-level operative clause boundary."""

    if (
        _article_range_group_header(amendment_text, start, insertion=True) is not None
        or _article_range_group_header(amendment_text, start, insertion=False) is not None
    ):
        return True
    if _coordinated_article_operation_boundary(amendment_text, start):
        return True
    header = _article_operation_header(amendment_text, start)
    if header is not None:
        return True
    insertion_header = _article_insertion_header(amendment_text, start)
    if insertion_header is not None:
        return True
    article_reference = _scan_article_reference(amendment_text, start)
    if article_reference is None:
        return False
    _target_text, cursor = article_reference
    cursor = _skip_space(amendment_text, cursor)
    if amendment_text.startswith("의", cursor):
        cursor = _skip_space(amendment_text, cursor + len("의"))
        if amendment_text.startswith("제목", cursor):
            return True
    if amendment_text.startswith("본문", cursor):
        cursor = _skip_space(amendment_text, cursor + len("본문"))
        if amendment_text.startswith("중", cursor):
            cursor = _skip_space(amendment_text, cursor + 1)
            return cursor < len(amendment_text) and amendment_text[cursor] in "\"“"
    if amendment_text.startswith("중", cursor):
        cursor = _skip_space(amendment_text, cursor + len("중"))
        return cursor < len(amendment_text) and amendment_text[cursor] in "\"“"
    # Article renumbering/migration is an independent source operation.  It
    # must delimit a preceding article payload even though the migration
    # family remains outside this replay parser and is kept as a residual.
    target_reference = _scan_target_reference(amendment_text, start)
    if target_reference is not None:
        _target_text, target_cursor = target_reference
        target_cursor = _skip_space(amendment_text, target_cursor)
        if target_cursor < len(amendment_text) and amendment_text[target_cursor] in "을를":
            target_cursor = _skip_space(amendment_text, target_cursor + 1)
            replacement_reference = _scan_article_reference(amendment_text, target_cursor)
            if replacement_reference is not None:
                _replacement_text, target_cursor = replacement_reference
                target_cursor = _skip_space(amendment_text, target_cursor)
                replacement_particle = next(
                    (
                        particle
                        for particle in ("으로", "로")
                        if amendment_text.startswith(particle, target_cursor)
                    ),
                    None,
                )
                if replacement_particle is not None:
                    target_cursor = _skip_space(
                        amendment_text,
                        target_cursor + len(replacement_particle),
                    )
                    if any(
                        amendment_text.startswith(ending, target_cursor)
                        for ending in ("한다", "하고", "하며", "하되", "하여")
                    ):
                        return True
    return _is_child_operation_boundary(amendment_text, start)


def _coordinated_article_operation_boundary(amendment_text: str, start: int) -> bool:
    """Recognize a finite bare-article operation list as a body boundary.

    This is a source-span delimiter, not a replay claim.  A flat article or
    child body must end before a later construction such as ``제21조의3 및
    제21조의5를 각각 다음과 같이 한다``; otherwise the later article's
    paragraphs are mistaken for nested payload under the preceding article.
    The operation itself remains outside this parser family until a typed
    article-group compiler owns it.
    """

    # Delimiters may carry a paragraph/item target (for example
    # ``제50조 및 제51조제2항을 각각 삭제한다``).  Use the complete typed
    # target scanner here; the article-only scanner would stop at ``제51조``
    # and leave ``제2항`` between the target and its operative particle,
    # causing the preceding whole-article body to absorb this clause.
    first = _scan_target_reference(amendment_text, start)
    if first is None:
        return False
    _first_text, cursor = first
    cursor = _skip_space(amendment_text, cursor)
    targets = 1
    while True:
        separator = next(
            (
                candidate
                for candidate in ("및", ",", "·", "ㆍ")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if separator is None:
            break
        cursor = _skip_space(amendment_text, cursor + len(separator))
        reference = _scan_target_reference(amendment_text, cursor)
        if reference is None:
            return False
        _target_text, cursor = reference
        cursor = _skip_space(amendment_text, cursor)
        targets += 1
    if targets < 2 or cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return False
    cursor = _skip_space(amendment_text, cursor + 1)
    if amendment_text.startswith("각각", cursor):
        cursor = _skip_space(amendment_text, cursor + len("각각"))
    if amendment_text.startswith("삭제한다", cursor):
        return True
    if amendment_text.startswith("신설한다", cursor):
        return True
    if not amendment_text.startswith("다음과", cursor):
        return False
    cursor = _skip_space(amendment_text, cursor + len("다음과"))
    if not amendment_text.startswith("같이", cursor):
        return False
    cursor = _skip_space(amendment_text, cursor + len("같이"))
    return amendment_text.startswith("한다", cursor)


def _next_article_operation_boundary(amendment_text: str, body_start: int) -> int | None:
    """Find the next typed article-level operation after a source body.

    References inside the body are not boundaries unless their suffix is an
    independently recognized operative production.  This keeps the scanner
    source-bound and avoids using the observed post-state as a delimiter.
    """

    cursor = body_start
    while True:
        candidate = amendment_text.find("제", cursor)
        if candidate < 0:
            return None
        if candidate > body_start and _is_article_operation_boundary(amendment_text, candidate):
            return candidate
        cursor = candidate + 1


def _article_operation_boundaries(amendment_text: str) -> tuple[int, ...]:
    """Collect article-level operation starts in one source scan."""

    starts = {
        anchor.start()
        for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text)
        if _is_article_operation_boundary(amendment_text, anchor.start())
    }
    # A scoped insertion group is article-owned source structure even when
    # its header starts at ``같은 조``.  Whole-article bodies must stop before
    # it so the later child payload is not swallowed as article text.
    starts.update(_scoped_insertion_group_header_starts(amendment_text))
    starts.update(_article_insertion_group_header_starts(amendment_text))
    starts.update(_article_replacement_group_header_starts(amendment_text))
    starts.update(_article_insertion_range_header_starts(amendment_text))
    starts.update(_article_replacement_range_header_starts(amendment_text))
    # Child-level operations are independent source spans even when they are
    # embedded after a whole-article payload.  Use their typed headers as
    # delimiters so a later paragraph/item mutation is not swallowed into the
    # preceding article body.  These starts grant no replay authority; the
    # child family still owns parsing and may emit a residual.
    starts.update(_scoped_operation_boundaries(amendment_text))
    starts.update(_scoped_insertion_boundaries(amendment_text))
    return tuple(sorted(starts))


def _article_replacement_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan complete flat whole-article replacement source spans."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = _article_operation_boundaries(amendment_text)
    candidate_starts: set[int] = set()
    for anchor in _ARTICLE_REPLACEMENT_PREFILTER_RE.finditer(amendment_text):
        cursor = anchor.start()
        while cursor < anchor.end():
            candidate = amendment_text.find("제", cursor, anchor.end())
            if candidate < 0:
                break
            if _article_operation_header(amendment_text, candidate) is not None:
                candidate_starts.add(candidate)
            cursor = candidate + 1
    for start in sorted(candidate_starts):
        header = _article_operation_header(amendment_text, start)
        if header is None:
            continue
        target_text, body_start, _header_end = header
        boundary_index = bisect_right(operation_boundaries, body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        end = boundary if boundary is not None else len(amendment_text)
        body_text = amendment_text[body_start:end]
        # A paragraph marker is admitted only through the typed, bounded
        # paragraph-body parser.  Other structured forms remain residual so
        # this scanner cannot silently turn nested item prose into an article
        # payload.
        target = _parse_target(target_text)
        if target is None:
            continue
        if any(marker in body_text for marker in _ARTICLE_PARAGRAPH_MARKERS) and (
            _structured_article_payload(body_text, target) is None
        ):
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=target_text,
                end=end,
                family="article_replacement",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(prior.start <= occurrence.start < prior.end for prior in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _article_repeal_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan exact bare ``제N조를 삭제한다`` source clauses.

    The scanner intentionally does not expand ranges or coordinated lists.
    A clause that names a paragraph/item, an ``내지`` range, or a different
    operation therefore remains a typed residual for the caller.
    """

    occurrences: list[_TargetOccurrence] = []
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        start = anchor.start()
        prefix = amendment_text[max(0, start - 24) : start].rstrip()
        if any(prefix.endswith(connector) for connector in ("내지", "및", ",", "·", "ㆍ", "와", "과")):
            # The second member of a range/list can itself look like a bare
            # ``제N조를 삭제한다`` clause.  Keep the complete coordinated
            # target as residual instead of silently narrowing it.
            continue
        reference = _scan_article_reference(amendment_text, start)
        if reference is None:
            continue
        target_text, cursor = reference
        cursor = _skip_space(amendment_text, cursor)
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("삭제한다", cursor):
            continue
        end = cursor + len("삭제한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=target_text,
                end=end,
                family="article_repeal",
            )
        )
    return tuple(occurrences)


def _article_repeal_group_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan an explicit list of bare articles followed by ``각각 삭제한다``.

    This production deliberately owns only a finite coordinated list.  It
    does not expand ``내지``/``부터`` ranges, inherit an article for a child
    target, or infer that a mixed article/paragraph list is article-scoped.
    Those forms remain residuals for a later grammar family.
    """

    occurrences: list[_TargetOccurrence] = []
    separators = ("및", ",", "·", "ㆍ")
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        start = anchor.start()
        first = _scan_article_reference(amendment_text, start)
        if first is None:
            continue
        first_text, cursor = first
        first_target = _parse_target(first_text)
        if first_target is None or any(
            value is not None
            for value in (first_target.paragraph, first_target.item, first_target.subitem)
        ):
            continue
        targets = [first_target]
        cursor = _skip_space(amendment_text, cursor)
        while True:
            separator = next(
                (candidate for candidate in separators if amendment_text.startswith(candidate, cursor)),
                None,
            )
            if separator is None:
                break
            cursor = _skip_space(amendment_text, cursor + len(separator))
            reference = _scan_article_reference(amendment_text, cursor)
            if reference is None:
                targets = []
                break
            target_text, cursor = reference
            target = _parse_target(target_text)
            if target is None or any(
                value is not None for value in (target.paragraph, target.item, target.subitem)
            ):
                targets = []
                break
            targets.append(target)
            cursor = _skip_space(amendment_text, cursor)
        if len(targets) < 2:
            continue
        if len(set(targets)) != len(targets):
            continue
        target_list_end = cursor
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("각각", cursor):
            continue
        cursor = _skip_space(amendment_text, cursor + len("각각"))
        if not amendment_text.startswith("삭제한다", cursor):
            continue
        end = cursor + len("삭제한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
        target_set = KoreanQuotedTargetSet(
            targets=tuple(targets), distribution=KoreanTargetDistribution.EXPLICIT_EACH
        )
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start:target_list_end],
                end=end,
                target_set=target_set,
                family="article_repeal_group",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _article_repeal_range_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan one bounded bare-article range marked ``각각 삭제한다``.

    Only one numeric range is admitted per occurrence.  Coordinated ranges,
    mixed article/child lists, article variants, and ranges without the
    explicit distribution marker remain residuals for a later grammar rule.
    """

    occurrences: list[_TargetOccurrence] = []
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        start = anchor.start()
        first = _scan_article_reference(amendment_text, start)
        if first is None:
            continue
        first_text, cursor = first
        first_target = _parse_target(first_text)
        if first_target is None:
            continue
        cursor = _skip_space(amendment_text, cursor)
        connector = next(
            (
                candidate
                for candidate in ("내지", "부터")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if connector is None:
            continue
        cursor = _skip_space(amendment_text, cursor + len(connector))
        endpoint = _scan_article_reference(amendment_text, cursor)
        if endpoint is None:
            continue
        endpoint_text, cursor = endpoint
        last_target = _parse_target(endpoint_text)
        if last_target is None:
            continue
        cursor = _skip_space(amendment_text, cursor)
        if amendment_text.startswith("까지", cursor):
            cursor = _skip_space(amendment_text, cursor + len("까지"))
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("각각", cursor):
            continue
        cursor = _skip_space(amendment_text, cursor + len("각각"))
        if not amendment_text.startswith("삭제한다", cursor):
            continue
        targets = _expand_article_numeric_range(first_target, last_target)
        if targets is None or len(targets) < 2:
            continue
        end = cursor + len("삭제한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start : cursor + len("삭제한다")],
                end=end,
                target_set=KoreanQuotedTargetSet(
                    targets=targets,
                    distribution=KoreanTargetDistribution.RANGE_EACH,
                ),
                family="article_repeal_range",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_repeal_group_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan a finite same-parent child list marked ``각각 삭제한다``."""

    occurrences: list[_TargetOccurrence] = []
    separators = ("및", ",", "·", "ㆍ", "와", "과")
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        start = anchor.start()
        first_target: KoreanQuotedTarget | None = None
        cursor: int | None = None

        # ``제45조중 제7항 및 제8항`` carries the article context outside the
        # child list.  The prefix scanner owns the ``중`` boundary.
        prefix = _scan_target_prefix(amendment_text, start)
        if prefix is not None:
            parent_text, prefix_cursor = prefix
            parent = _parse_target(parent_text)
            if parent is not None and all(
                value is None for value in (parent.paragraph, parent.item, parent.subitem)
            ):
                component = _scan_component_reference(amendment_text, prefix_cursor)
                if component is not None:
                    component_text, component_end = component
                    first_target = _target_with_component(parent, component_text)
                    cursor = _skip_space(amendment_text, component_end)

        if first_target is None:
            reference = _scan_target_reference(amendment_text, start)
            if reference is None:
                continue
            first_text, reference_cursor = reference
            first_target = _parse_target(first_text)
            if first_target is None or all(
                value is None
                for value in (first_target.paragraph, first_target.item, first_target.subitem)
            ):
                continue
            cursor = _skip_space(amendment_text, reference_cursor)
        if cursor is None:
            raise AssertionError("invariant violated: cursor is not None")

        targets = [first_target]
        distribution = KoreanTargetDistribution.EXPLICIT_EACH
        range_connector = next(
            (candidate for candidate in ("내지", "부터") if amendment_text.startswith(candidate, cursor)),
            None,
        )
        if range_connector is not None:
            cursor = _skip_space(amendment_text, cursor + len(range_connector))
            endpoint: KoreanQuotedTarget | None = None
            reference = _scan_target_reference(amendment_text, cursor)
            if reference is not None:
                endpoint_text, endpoint_end = reference
                endpoint = _parse_target(endpoint_text)
                if endpoint is not None:
                    cursor = _skip_space(amendment_text, endpoint_end)
            else:
                component = _scan_component_reference(amendment_text, cursor)
                if component is not None:
                    component_text, component_end = component
                    component_value = _parse_component_value(component_text)
                    if component_value is not None:
                        kind, _label = component_value
                        endpoint = _target_with_component(
                            _component_context_for_target(first_target, kind), component_text
                        )
                        cursor = _skip_space(amendment_text, component_end)
            if cursor is not None and amendment_text.startswith("까지", cursor):
                cursor = _skip_space(amendment_text, cursor + len("까지"))
            expanded = _expand_scoped_numeric_range(first_target, endpoint) if endpoint else None
            if expanded is None:
                continue
            targets = list(expanded)
            distribution = KoreanTargetDistribution.RANGE_EACH
        else:
            while True:
                separator = next(
                    (candidate for candidate in separators if amendment_text.startswith(candidate, cursor)),
                    None,
                )
                if separator is None:
                    break
                cursor = _skip_space(amendment_text, cursor + len(separator))
                reference = _scan_target_reference(amendment_text, cursor)
                target: KoreanQuotedTarget | None = None
                if reference is not None:
                    target_text, target_end = reference
                    target = _parse_target(target_text)
                    if target is not None:
                        cursor = _skip_space(amendment_text, target_end)
                else:
                    component = _scan_component_reference(amendment_text, cursor)
                    if component is not None:
                        component_text, component_end = component
                        component_value = _parse_component_value(component_text)
                        if component_value is not None:
                            kind, _label = component_value
                            target = _target_with_component(
                                _component_context_for_target(first_target, kind), component_text
                            )
                            cursor = _skip_space(amendment_text, component_end)
                if target is None or (
                    target.paragraph is None
                    and target.item is None
                    and target.subitem is None
                ):
                    targets = []
                    break
                if (
                    target.article != first_target.article
                    or target.article_variant != first_target.article_variant
                ):
                    targets = []
                    break
                targets.append(target)

        if len(targets) < 2 or len(set(targets)) != len(targets):
            continue
        target_list_end = cursor
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("각각", cursor):
            continue
        cursor = _skip_space(amendment_text, cursor + len("각각"))
        if not amendment_text.startswith("삭제한다", cursor):
            continue
        end = cursor + len("삭제한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
        target_set = KoreanQuotedTargetSet(
            targets=tuple(targets), distribution=distribution
        )
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start:target_list_end],
                end=end,
                target_set=target_set,
                family="scoped_repeal_group",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_repeal_shorthand_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan ``동조제...를 삭제한다`` with a typed article antecedent."""

    occurrences: list[_TargetOccurrence] = []
    for match in _SCOPED_REPEAL_SHORTHAND_PREFILTER_RE.finditer(amendment_text):
        start = match.start()
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            continue
        _parent_text, parent = context
        cursor = _skip_space(amendment_text, start + len("동조"))
        component = _scan_component_reference(amendment_text, cursor)
        if component is None:
            continue
        component_text, cursor = component
        target = _target_with_component(parent, component_text)
        if target is None:
            continue
        cursor = _skip_space(amendment_text, cursor)
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("삭제한다", cursor):
            continue
        end = cursor + len("삭제한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=f"동조{component_text}",
                end=end,
                family="scoped_repeal_shorthand",
            )
        )
    return tuple(occurrences)


def _scoped_repeal_same_article_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan ``같은 조 제...`` child repeals with typed article context."""

    occurrences: list[_TargetOccurrence] = []
    separators = ("및", ",", "·", "ㆍ", "와", "과")
    for start in _scoped_repeal_same_article_prefilter_starts(amendment_text):
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            continue
        _parent_text, parent = context
        cursor = _skip_space(amendment_text, start + len("같은"))
        if not amendment_text.startswith("조", cursor):
            continue
        cursor = _skip_space(amendment_text, cursor + len("조"))
        component = _scan_component_reference(amendment_text, cursor)
        if component is None:
            continue
        component_text, cursor = component
        first_target = _target_with_component(parent, component_text)
        if first_target is None:
            continue
        targets = [first_target]
        distribution: KoreanTargetDistribution | None = None
        cursor = _skip_space(amendment_text, cursor)
        range_connector = next(
            (
                candidate
                for candidate in ("내지", "부터")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if range_connector is not None:
            cursor = _skip_space(amendment_text, cursor + len(range_connector))
            endpoint = _scan_component_reference(amendment_text, cursor)
            if endpoint is None:
                continue
            endpoint_text, cursor = endpoint
            last_target = _target_with_component(parent, endpoint_text)
            if last_target is None:
                continue
            cursor = _skip_space(amendment_text, cursor)
            if amendment_text.startswith("까지", cursor):
                cursor = _skip_space(amendment_text, cursor + len("까지"))
            expanded = _expand_scoped_numeric_range(first_target, last_target)
            if expanded is None:
                continue
            targets = list(expanded)
            distribution = KoreanTargetDistribution.RANGE_EACH
        else:
            while True:
                separator = next(
                    (
                        candidate
                        for candidate in separators
                        if amendment_text.startswith(candidate, cursor)
                    ),
                    None,
                )
                if separator is None:
                    break
                cursor = _skip_space(amendment_text, cursor + len(separator))
                component = _scan_component_reference(amendment_text, cursor)
                if component is None:
                    targets = []
                    break
                component_text, component_end = component
                target = _target_with_component(parent, component_text)
                if target is None:
                    targets = []
                    break
                cursor = _skip_space(amendment_text, component_end)
                targets.append(target)
            if len(targets) >= 2:
                distribution = KoreanTargetDistribution.EXPLICIT_EACH
        if not targets or len(set(targets)) != len(targets):
            continue
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if len(targets) >= 2:
            if not amendment_text.startswith("각각", cursor):
                continue
            cursor = _skip_space(amendment_text, cursor + len("각각"))
        if not amendment_text.startswith("삭제한다", cursor):
            continue
        end = cursor + len("삭제한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
        target_set = (
            KoreanQuotedTargetSet(targets=tuple(targets), distribution=distribution)
            if len(targets) >= 2 and distribution is not None
            else None
        )
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start : cursor + len("삭제한다")],
                end=end,
                target_set=target_set,
                family="scoped_repeal_same_article",
            )
        )
    return tuple(occurrences)


def _scoped_repeal_same_article_prefilter_starts(text: str) -> tuple[int, ...]:
    """Return same-article starts whose immediate shape is repeal-like.

    This is a routing prefilter only.  It deliberately stops at the first
    operation boundary, so an earlier ``같은 조 ... 중`` replacement cannot
    consume a later ``같은 조 ... 삭제한다`` clause as one false candidate.
    """

    starts: list[int] = []
    for match in _SCOPED_REPEAL_SAME_ARTICLE_ANCHOR_RE.finditer(text):
        start = match.start()
        cursor = _skip_space(text, match.end())
        component = _scan_component_reference(text, cursor)
        if component is None:
            continue
        _component_text, cursor = component
        cursor = _skip_space(text, cursor)
        if cursor < len(text) and text[cursor] in "을를":
            cursor = _skip_space(text, cursor + 1)
            if text.startswith("삭제한다", cursor):
                starts.append(start)
            continue
        if not any(text.startswith(candidate, cursor) for candidate in ("내지", "부터", *("및", ",", "·", "ㆍ", "와", "과"))):
            continue
        boundary = text.find(".", cursor, min(len(text), cursor + 180))
        window_end = boundary if boundary >= 0 else min(len(text), cursor + 180)
        window = text[cursor:window_end]
        if "각각" in window and "삭제한다" in window:
            starts.append(start)
    return tuple(starts)


def _scoped_repeal_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan exact single child-level ``제...조제...를 삭제한다`` clauses.

    This scanner owns only the complete source construction.  It rejects a
    coordinated/ranged target before the particle and does not interpret
    ``동조`` shorthand or a continuation ending such as ``삭제하고``.
    """

    occurrences: list[_TargetOccurrence] = []
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        start = anchor.start()
        prefix = amendment_text[max(0, start - 24) : start].rstrip()
        if any(prefix.endswith(connector) for connector in ("내지", "및", ",", "·", "ㆍ", "와", "과")):
            continue
        reference = _scan_target_reference(amendment_text, start)
        if reference is None:
            continue
        target_text, cursor = reference
        target = _parse_target(target_text)
        if target is None or (
            target.paragraph is None
            and target.item is None
            and target.subitem is None
        ):
            continue
        cursor = _skip_space(amendment_text, cursor)
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("삭제한다", cursor):
            continue
        end = cursor + len("삭제한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=target_text,
                end=end,
                family="scoped_repeal",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_replacement_header(
    amendment_text: str,
    start: int,
) -> tuple[str, int, int] | None:
    """Scan one explicit child target followed by ``다음과 같이 한다``."""

    reference = _scan_target_reference(amendment_text, start)
    if reference is None:
        return None
    target_text, cursor = reference
    target = _parse_target(target_text)
    if target is None or (
        target.paragraph is None
        and target.item is None
        and target.subitem is None
    ):
        return None
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("다음과", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("다음과"))
    if not amendment_text.startswith("같이", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("한다", cursor):
        return None
    cursor += len("한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return target_text, _skip_space(amendment_text, cursor), cursor


@dataclass(frozen=True, slots=True)
class _ScopedReplacementAllChildrenHeader:
    """Typed header for ``제N조제M항 각호를 다음과 같이 한다``."""

    target_text: str
    target: KoreanQuotedTarget
    body_start: int
    header_end: int


def _scoped_replacement_all_children_header(
    amendment_text: str,
    start: int,
) -> _ScopedReplacementAllChildrenHeader | None:
    """Scan the bounded paragraph ``각호`` replacement construction.

    The source names a paragraph and then explicitly scopes the operation to
    its numbered items.  The paragraph itself is never a replacement target;
    the body is lowered to one item operation per source-listed ordinal.
    """

    reference = _scan_target_reference(amendment_text, start)
    if reference is None:
        return None
    target_text, cursor = reference
    target = _parse_target(target_text)
    if target is None or target.paragraph is None or target.item is not None or target.subitem is not None:
        return None
    cursor = _skip_space(amendment_text, cursor)
    if amendment_text.startswith("각호", cursor):
        cursor += len("각호")
    elif amendment_text.startswith("각 호", cursor):
        cursor += len("각 호")
    else:
        return None
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("다음과", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("다음과"))
    if not amendment_text.startswith("같이", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("한다", cursor):
        return None
    cursor += len("한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return _ScopedReplacementAllChildrenHeader(
        target_text=target_text,
        target=target,
        body_start=_skip_space(amendment_text, cursor),
        header_end=cursor,
    )


def _scoped_replacement_all_children_payloads(
    body_text: str,
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """Parse complete sequential numeric item bodies.

    The return value is ``(labels, payloads)``.  It deliberately accepts only
    ``1. ... 2. ...`` style item markers at the body boundary and rejects
    nested child markers, annex/table markers, and non-sequential ordinals.
    """

    body = body_text.strip()
    markers = _article_item_marker_positions(body)
    if not markers or markers[0][0] != 0:
        return None
    expected = tuple(str(index + 1) for index in range(len(markers)))
    labels = tuple(label for _position, label in markers)
    if labels != expected:
        return None
    payloads: list[str] = []
    for index, (position, label) in enumerate(markers):
        end = markers[index + 1][0] if index + 1 < len(markers) else len(body)
        payload = body[position:end].strip()
        marker_end = payload.find(".") + 1
        if marker_end <= 0 or not payload[marker_end:].strip():
            return None
        remainder = payload[marker_end:].lstrip()
        if _has_nested_child_marker(remainder) or "[별표" in remainder or "[별지" in remainder:
            return None
        payloads.append(payload)
    return labels, tuple(payloads)


@dataclass(frozen=True, slots=True)
class _ScopedReplacementGroupHeader:
    """Typed header for a finite same-parent child replacement list."""

    target_text: str
    targets: tuple[KoreanQuotedTarget, ...]
    body_start: int
    header_end: int
    inferred_context: bool = False


def _scoped_replacement_group_header(
    amendment_text: str,
    start: int,
) -> _ScopedReplacementGroupHeader | None:
    """Scan ``제...조제... 및 제...항을 각각 다음과 같이 한다``."""

    inferred_context = False
    first_text: str
    first_target: KoreanQuotedTarget | None
    if amendment_text.startswith("동조", start) or amendment_text.startswith("같은", start):
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            return None
        parent_text, parent = context
        if amendment_text.startswith("동조", start):
            cursor = _skip_space(amendment_text, start + len("동조"))
            prefix = "동조"
        else:
            cursor = _skip_space(amendment_text, start + len("같은"))
            if not amendment_text.startswith("조", cursor):
                return None
            cursor = _skip_space(amendment_text, cursor + len("조"))
            prefix = "같은 조"
        component = _scan_component_reference(amendment_text, cursor)
        if component is None:
            return None
        component_text, cursor = component
        first_target = _target_with_component(parent, component_text)
        first_text = f"{prefix}{component_text}"
        inferred_context = True
    else:
        first_reference = _scan_target_reference(amendment_text, start)
        if first_reference is None:
            return None
        first_text, cursor = first_reference
        first_target = _parse_target(first_text)
    if first_target is None or not any(
        value is not None
        for value in (first_target.paragraph, first_target.item, first_target.subitem)
    ):
        return None
    targets = [first_target]
    cursor = _skip_space(amendment_text, cursor)
    while True:
        separator = next(
            (
                candidate
                for candidate in ("및", ",", "·", "ㆍ")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if separator is None:
            break
        cursor = _skip_space(amendment_text, cursor + len(separator))
        candidate: KoreanQuotedTarget | None = None
        reference: tuple[str, int] | None = None
        if amendment_text.startswith("동조", cursor):
            # ``동조제2항제1호`` inherits the explicit first target's article
            # identity.  Resolve the ordered components through the existing
            # shorthand scanner; never re-key the target from a raw label.
            article_parent = KoreanQuotedTarget(
                article=first_target.article,
                article_variant=first_target.article_variant,
            )
            shorthand = _scan_shorthand_target(
                amendment_text,
                cursor + len("동조"),
                article_parent,
            )
            if shorthand is None:
                return None
            candidate, cursor = shorthand
            inferred_context = True
        else:
            reference = _scan_target_reference(amendment_text, cursor)
        if candidate is None and reference is not None:
            candidate_text, next_cursor = reference
            candidate = _parse_target(candidate_text)
            cursor = next_cursor
        elif candidate is None:
            component = _scan_component_reference(amendment_text, cursor)
            if component is None:
                return None
            component_text, next_cursor = component
            first_kind = (
                "목"
                if first_target.subitem is not None
                else "호"
                if first_target.item is not None
                else "항"
            )
            candidate = _target_with_component(
                _component_context_for_target(first_target, first_kind),
                component_text,
            )
            cursor = next_cursor
        if candidate is None:
            return None
        if not any(
            value is not None
            for value in (candidate.paragraph, candidate.item, candidate.subitem)
        ):
            return None
        targets.append(candidate)
        cursor = _skip_space(amendment_text, cursor)
    if len(targets) < 2 or len(set(targets)) != len(targets):
        return None
    first = targets[0]
    first_depth = sum(value is not None for value in (first.paragraph, first.item, first.subitem))
    if any(
        candidate.article != first.article
        or candidate.article_variant != first.article_variant
        or sum(value is not None for value in (candidate.paragraph, candidate.item, candidate.subitem))
        != first_depth
        for candidate in targets[1:]
    ):
        return None
    target_list_end = cursor
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("각각", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("각각"))
    if not amendment_text.startswith("다음과", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("다음과"))
    if not amendment_text.startswith("같이", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("한다", cursor):
        return None
    cursor += len("한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return _ScopedReplacementGroupHeader(
        target_text=amendment_text[start:target_list_end],
        targets=tuple(targets),
        body_start=_skip_space(amendment_text, cursor),
        header_end=cursor,
        inferred_context=inferred_context,
    )


def _scoped_replacement_group_header_starts(amendment_text: str) -> tuple[int, ...]:
    """Return prefiltered starts that resolve through the typed group header."""

    starts = {
        match.start()
        for match in _SCOPED_REPLACEMENT_GROUP_PREFILTER_RE.finditer(amendment_text)
    }
    starts.update(
        match.start()
        for match in _SCOPED_REPLACEMENT_GROUP_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
    )
    return tuple(
        sorted(start for start in starts if _scoped_replacement_group_header(amendment_text, start))
    )


def _scoped_operation_boundaries(amendment_text: str) -> tuple[int, ...]:
    """Collect exact child-replacement starts for body delimiting."""

    starts: set[int] = set()
    starts.update(_scoped_replacement_range_header_starts(amendment_text))
    starts.update(_scoped_replacement_group_header_starts(amendment_text))
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        start = anchor.start()
        if _scoped_replacement_all_children_header(amendment_text, start) is not None:
            starts.add(start)
            continue
        if _scoped_replacement_group_header(amendment_text, start) is not None:
            starts.add(start)
            continue
        if _scoped_replacement_header(amendment_text, start) is not None:
            starts.add(start)
            continue
        reference = _scan_target_reference(amendment_text, start)
        if reference is None:
            continue
        _target_text, cursor = reference
        cursor = _skip_space(amendment_text, cursor)
        if not amendment_text.startswith("각", cursor):
            continue
        cursor = _skip_space(amendment_text, cursor + 1)
        if not amendment_text.startswith("호", cursor):
            continue
        if amendment_text.find("다음과 같이 한다.", cursor, cursor + 120) >= 0:
            starts.add(start)
    return tuple(sorted(starts))


def _next_editorial_omission_boundary(text: str, start: int) -> int | None:
    """Find the first typed omission unit after a flat child body."""

    cursor = start
    while cursor < len(text):
        candidate = min(
            (
                position
                for marker in _CIRCLED_OMISSION_LABELS
                for position in (text.find(marker, cursor),)
                if position >= 0
            ),
            default=-1,
        )
        if candidate < 0:
            return None
        if _consume_editorial_omission_unit(text, candidate) is not None:
            return candidate
        cursor = candidate + 1


def _child_body_opener_end(text: str, target: KoreanQuotedTarget) -> int | None:
    """Return the end of an explicit paragraph/item body ordinal."""

    cursor = _skip_space(text, 0)
    label = target.subitem or target.item or target.paragraph
    if label is None:
        return None
    # Variant children (for example ``1의2.``) have a distinct source
    # ordinal.  Do not collapse them to the base number: doing so would make
    # two sibling payloads share one opener and could silently assign text to
    # the wrong provision.
    if "의" in label:
        if not text.startswith(label, cursor):
            return None
        cursor += len(label)
        if cursor < len(text) and text[cursor] == ".":
            cursor += 1
        if cursor < len(text) and not text[cursor].isspace():
            return None
        return cursor
    numeric = label.split("의", 1)[0]
    circled = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
    if numeric.isdigit() and 1 <= int(numeric) <= len(circled):
        if text.startswith(circled[int(numeric) - 1], cursor):
            return cursor + 1
    if not text.startswith(numeric, cursor):
        return None
    cursor += len(numeric)
    if cursor < len(text) and text[cursor] == ".":
        cursor += 1
    if cursor < len(text) and not text[cursor].isspace():
        return None
    return cursor


def _has_nested_child_marker(text: str) -> bool:
    """Detect a conservative child-ordinal marker after a scoped opener.

    The flat production owns one node's prose only.  Numeric item markers,
    circled paragraph markers, and Hangul subitem markers are enough to reject
    the common structured forms without treating arbitrary source prose as a
    replay instruction.  A false positive remains a typed residual; it never
    widens the mutation.
    """

    for index, character in enumerate(text):
        if character in _ARTICLE_PARAGRAPH_MARKERS:
            return True
        if index and not text[index - 1].isspace():
            continue
        if character.isdigit():
            cursor = index
            while cursor < len(text) and cursor - index < 4 and text[cursor].isdigit():
                cursor += 1
            if cursor < len(text) and text[cursor] in ".)":
                return True
        elif character in _KOREAN_SUBITEM_LABELS:
            marker_end = index + 2
            if (
                index + 1 < len(text)
                and text[index + 1] in ".)"
                and marker_end < len(text)
                and text[marker_end].isspace()
            ):
                return True
    return False


def _scoped_replacement_all_children_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan complete paragraph ``각호`` replacement spans."""

    occurrences: list[_TargetOccurrence] = []
    prefilter_matches = tuple(
        _SCOPED_REPLACEMENT_ALL_CHILDREN_PREFILTER_RE.finditer(amendment_text)
    )
    operation_boundaries = tuple(
        sorted(
            set(_article_operation_boundaries(amendment_text))
            | set(_scoped_operation_boundaries(amendment_text))
            | {occurrence.start for occurrence in _article_repeal_occurrences(amendment_text)}
            | {occurrence.start for occurrence in _scoped_repeal_occurrences(amendment_text)}
        )
    )
    for match in prefilter_matches:
        start = match.start()
        header = _scoped_replacement_all_children_header(amendment_text, start)
        if header is None:
            # A broad classifier may begin at a preceding article anchor;
            # route each exact typed anchor separately.
            cursor = start
            while cursor < match.end():
                candidate = amendment_text.find("제", cursor, match.end())
                if candidate < 0:
                    break
                candidate_header = _scoped_replacement_all_children_header(
                    amendment_text, candidate
                )
                if candidate_header is not None:
                    header = candidate_header
                    start = candidate
                    break
                cursor = candidate + 1
        if header is None:
            continue
        boundary_index = bisect_right(operation_boundaries, header.body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", header.body_start)
        omission_boundary = _next_editorial_omission_boundary(amendment_text, header.body_start)
        for candidate in (editorial_boundary, omission_boundary):
            if candidate is not None and candidate >= 0 and (
                boundary is None or candidate < boundary
            ):
                boundary = candidate
        end = boundary if boundary is not None else len(amendment_text)
        body_text = amendment_text[header.body_start:end].strip()
        parsed = _scoped_replacement_all_children_payloads(body_text)
        if parsed is None:
            continue
        labels, payloads = parsed
        targets = tuple(
            KoreanQuotedTarget(
                article=header.target.article,
                article_variant=header.target.article_variant,
                paragraph=header.target.paragraph,
                item=label,
            )
            for label in labels
        )
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=header.target_text,
                end=header.body_start + len(body_text),
                target_set=KoreanQuotedTargetSet(
                    targets=targets,
                    distribution=KoreanTargetDistribution.ALL_CHILDREN,
                ),
                payload_texts=payloads,
                family="scoped_replacement_all_children",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_replacement_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan complete flat child replacement source spans."""

    occurrences: list[_TargetOccurrence] = []
    prefilter_matches = tuple(_SCOPED_REPLACEMENT_PREFILTER_RE.finditer(amendment_text))
    operation_boundaries = tuple(
        sorted(
            set(_article_operation_boundaries(amendment_text))
            | set(_scoped_operation_boundaries(amendment_text))
            | {occurrence.start for occurrence in _article_repeal_occurrences(amendment_text)}
            | {occurrence.start for occurrence in _scoped_repeal_occurrences(amendment_text)}
        )
    )
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        if not any(match.start() <= anchor.start() < match.end() for match in prefilter_matches):
            continue
        header = _scoped_replacement_header(amendment_text, anchor.start())
        if header is None:
            continue
        target_text, body_start, _header_end = header
        boundary_index = bisect_right(operation_boundaries, body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", body_start)
        omission_boundary = _next_editorial_omission_boundary(amendment_text, body_start)
        for candidate in (editorial_boundary, omission_boundary):
            if candidate is not None and candidate >= 0 and (boundary is None or candidate < boundary):
                boundary = candidate
        end = boundary if boundary is not None else len(amendment_text)
        body_text = amendment_text[body_start:end].strip()
        target = _parse_target(target_text)
        if target is None or _child_body_opener_end(body_text, target) is None:
            continue
        opener_end = _child_body_opener_end(body_text, target)
        if opener_end is None:
            raise AssertionError("invariant violated: opener_end is not None")
        remainder = body_text[opener_end:]
        if (
            _has_nested_child_marker(remainder)
            and _structured_scoped_payload(body_text, target) is None
        ) or any(marker in remainder for marker in ("[별표", "[별지")):
            continue
        occurrences.append(
            _TargetOccurrence(
                start=anchor.start(),
                target_text=target_text,
                end=body_start + len(body_text),
                family="scoped_replacement",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_insertion_header(
    amendment_text: str,
    start: int,
) -> tuple[str, str, KoreanQuotedTarget, int, int] | None:
    """Scan ``제...조...에 제...항/호/목을 신설한다``.

    The returned values are ``(parent_text, child_text, inserted_target,
    body_start, header_end)``.  Only one explicitly named child is admitted;
    coordinated/ranged child references fail before a claim exists.
    """

    parent_reference = _scan_target_reference(amendment_text, start)
    if parent_reference is None:
        return None
    parent_text, cursor = parent_reference
    parent = _parse_target(parent_text)
    if parent is None:
        return None
    cursor = _skip_space(amendment_text, cursor)
    if not amendment_text.startswith("에", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    child_reference = _scan_component_reference(amendment_text, cursor)
    if child_reference is None:
        return None
    child_text, cursor = child_reference
    child_value = _parse_component_value(child_text)
    if child_value is None:
        return None
    child_kind, child_label = child_value
    if child_kind == "항":
        if parent.paragraph is not None or parent.item is not None or parent.subitem is not None:
            return None
        target = KoreanQuotedTarget(
            article=parent.article,
            article_variant=parent.article_variant,
            paragraph=child_label,
        )
    elif child_kind == "호":
        if parent.item is not None or parent.subitem is not None:
            return None
        target = KoreanQuotedTarget(
            article=parent.article,
            article_variant=parent.article_variant,
            paragraph=parent.paragraph,
            item=child_label,
        )
    else:
        if parent.item is None or parent.subitem is not None:
            return None
        target = KoreanQuotedTarget(
            article=parent.article,
            article_variant=parent.article_variant,
            paragraph=parent.paragraph,
            item=parent.item,
            subitem=child_label,
        )
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if amendment_text.startswith("다음과", cursor):
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("신설한다", cursor):
        return None
    cursor += len("신설한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return parent_text, child_text, target, _skip_space(amendment_text, cursor), cursor


def _scoped_insertion_context_article(
    amendment_text: str,
    start: int,
) -> tuple[str, KoreanQuotedTarget] | None:
    """Resolve the explicit article antecedent owned by ``동조``.

    ``동조`` is a source-language anaphor, not a global search permission.  We
    accept it only when the nearest explicit article reference is immediately
    followed by a typed coordinating operative ending (``하고``, ``하며``,
    ``하되``, or their deletion/insertion variants).  A bare or distant
    antecedent remains a residual instead of being guessed from the observed
    tree.
    """

    candidates = tuple(_ARTICLE_ANCHOR_RE.finditer(amendment_text, max(0, start - 320), start))
    for anchor in reversed(candidates):
        # Article-shaped text inside a quoted old/new payload is a source
        # citation/value, never the operative article that owns a later
        # ``동조`` anaphor.  The bounded lexical quote check is deliberately
        # performed before target parsing; it cannot broaden scope or grant
        # replay authority, and prevents a later quoted ``제4조`` from
        # hijacking an explicit ``제7조`` antecedent.
        if _article_anchor_inside_quoted_span(amendment_text, anchor.start()):
            continue
        reference = _scan_article_reference(amendment_text, anchor.start())
        if reference is None:
            continue
        parent_text, cursor = reference
        # Article-shaped citations occur frequently inside an operative
        # clause (for example ``법 제52조의 규정에 의하여``).  They are
        # source references, not article-operation antecedents for the later
        # ``동조``/``같은 조`` anaphor.  Keep the context resolver fail-closed
        # here so a citation cannot hijack the named target scope.  The
        # operative candidate remains available in the same bounded window.
        citation_prefix = amendment_text[max(0, anchor.start() - 24) : anchor.start()]
        citation_tail = amendment_text[_skip_space(amendment_text, cursor) :]
        if _ARTICLE_CONTEXT_CITATION_PREFIX_RE.search(citation_prefix) or citation_tail.startswith(
            (
                "의 규정",
                "의 적용",
                "의 취지",
                "의 경우",
                "의 범위",
                "에 따라",
                "에 따른",
                "에 의하여",
                "에 의한",
            )
        ):
            continue
        parent = _parse_target(parent_text)
        if parent is None or parent.paragraph is not None or parent.item is not None or parent.subitem is not None:
            continue
        between = amendment_text[cursor:start].rstrip()
        if len(between) > 260:
            continue
        if not any(
            between.endswith(suffix)
            for suffix in (
                "하고",
                "하고,",
                "하며",
                "하며,",
                "하되",
                "하되,",
                "삭제하며",
                "삭제하며,",
                "신설하고",
                "신설하고,",
                "로,",
                "으로,",
                "한다,",
                "한다.",
            )
        ):
            continue
        return parent_text, parent
    return None


def _same_child_shorthand_context(
    amendment_text: str,
    start: int,
    child_kind: str,
) -> tuple[str, KoreanQuotedTarget] | None:
    """Resolve a witnessed ``동항/동호/동목`` child antecedent.

    Older Korean amendment text uses ``동호중`` after an explicit child
    clause (for example ``제2조제8호중 ... 삽입하고, 동호중 ...``).  This
    is narrower than ``동조``: the preceding target must carry the same
    child level, and the intervening source text must end in a coordinating
    operative connector.  A missing or non-unique context remains a typed
    residual; this helper never searches the observed tree for a target.
    """

    if child_kind not in {"항", "호", "목"}:
        return None
    candidates = tuple(
        _ARTICLE_ANCHOR_RE.finditer(amendment_text, max(0, start - 320), start)
    )
    for anchor in reversed(candidates):
        if _article_anchor_inside_quoted_span(amendment_text, anchor.start()):
            continue
        reference = _scan_target_reference(amendment_text, anchor.start())
        if reference is None:
            continue
        target_text, cursor = reference
        target = _parse_target(target_text)
        if target is None:
            continue
        separated_component_context = False
        # Legacy drafting sometimes writes ``제11조중 제2항을 ... 하며,
        # 동항중 ...`` rather than the contiguous ``제11조제2항`` form.  The
        # component after ``중`` is still an explicit typed antecedent; do
        # not infer it from the observed tree or from a sibling label.
        component_cursor = _skip_space(amendment_text, cursor)
        if amendment_text.startswith("중", component_cursor):
            component_cursor = _skip_space(amendment_text, component_cursor + len("중"))
            component_reference = _scan_component_reference(amendment_text, component_cursor)
            if component_reference is not None:
                component_text, component_end = component_reference
                component_target = (
                    _target_with_component(target, component_text)
                    if target.paragraph is None
                    and target.item is None
                    and target.subitem is None
                    else None
                )
                if component_target is not None:
                    target_text = amendment_text[anchor.start() : component_end]
                    cursor = component_end
                    target = component_target
                    separated_component_context = True
        if separated_component_context:
            # ``제11조중 제2항을 제3항으로하며, 동항중 ...`` is a
            # renumber/migration sequence.  The shorthand's source identity
            # is not paragraph 2 after that operation; admitting it here would
            # silently rekey the child.  Keep the context as a residual until
            # a migration-aware elaborator owns the lineage event.
            transition_cursor = _skip_space(amendment_text, cursor)
            if transition_cursor < len(amendment_text) and amendment_text[transition_cursor] in "을를":
                transition_cursor = _skip_space(amendment_text, transition_cursor + 1)
                replacement_component = _scan_component_reference(
                    amendment_text, transition_cursor
                )
                if replacement_component is not None:
                    replacement_text, replacement_end = replacement_component
                    replacement_value = _parse_component_value(replacement_text)
                    if replacement_value is not None:
                        replacement_kind, _replacement_label = replacement_value
                        after_replacement = _skip_space(amendment_text, replacement_end)
                        if (
                            replacement_kind == child_kind
                            and after_replacement < len(amendment_text)
                            and amendment_text.startswith(("으로", "로"), after_replacement)
                        ):
                            continue
        has_level = {
            "항": target.paragraph is not None
            and target.item is None
            and target.subitem is None,
            "호": target.item is not None and target.subitem is None,
            "목": target.subitem is not None,
        }[child_kind]
        if not has_level:
            continue
        citation_prefix = amendment_text[max(0, anchor.start() - 24) : anchor.start()]
        citation_tail = amendment_text[_skip_space(amendment_text, cursor) :]
        if _ARTICLE_CONTEXT_CITATION_PREFIX_RE.search(citation_prefix) or citation_tail.startswith(
            (
                "의 규정",
                "의 적용",
                "의 취지",
                "의 경우",
                "의 범위",
                "에 따라",
                "에 따른",
                "에 의하여",
                "에 의한",
            )
        ):
            continue
        between = amendment_text[cursor:start].rstrip()
        if len(between) > 320:
            continue
        if not any(
            between.endswith(suffix)
            for suffix in (
                "하고",
                "하고,",
                "하며",
                "하며,",
                "하되",
                "하되,",
                "삽입하고",
                "삽입하고,",
                "삽입하며",
                "삽입하며,",
                "삽입하되",
                "삽입하되,",
                "삭제하고",
                "삭제하고,",
                "삭제하며",
                "삭제하며,",
                "로,",
                "으로,",
                "한다,",
                "한다.",
            )
        ):
            continue
        return target_text, target
    return None


def _same_child_shorthand_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan finite same-child shorthand targets with explicit context."""

    occurrences: list[_TargetOccurrence] = []
    for match in _SAME_CHILD_SHORTHAND_PREFILTER_RE.finditer(amendment_text):
        start = match.start()
        child_kind = amendment_text[start + 1]
        context = _same_child_shorthand_context(amendment_text, start, child_kind)
        if context is None:
            continue
        target_text, target = context
        prefix_end = start + 2
        end = _skip_space(amendment_text, prefix_end + len("중"))
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start:prefix_end],
                end=end,
                family="quoted_replacement_shorthand",
                resolved_target=target,
            )
        )
    return tuple(occurrences)


def _article_anchor_inside_quoted_span(text: str, start: int) -> bool:
    """Return whether one article anchor is lexically inside a quote.

    Korean amendment clauses use both ASCII and paired curly quotation marks.
    This is only a source-token boundary check: the typed target parser still
    owns the article reference and the context resolver remains fail-closed.
    """

    # This helper is called for every article-shaped token while routing
    # context shorthand.  Walking the whole prefix in Python made a long
    # amendment quadratic (the 30k real-source profile spent ~5s here).  The
    # lexical predicate is equivalent when expressed through the C-level
    # string scans: ASCII quotes toggle by parity, while the most recent curly
    # delimiter determines whether a paired quote is open.  This remains a
    # prefilter only; it never grants target or replay authority.
    ascii_open = text.count('"', 0, start) % 2 == 1
    curly_open = text.rfind("“", 0, start) > text.rfind("”", 0, start)
    return ascii_open or curly_open


def _scoped_insertion_shorthand_header(
    amendment_text: str,
    start: int,
) -> tuple[str, str, KoreanQuotedTarget, int, int] | None:
    """Scan ``동조에 제...항/호/목을 신설한다`` with a typed antecedent."""

    if not amendment_text.startswith("동조", start):
        return None
    cursor = _skip_space(amendment_text, start + len("동조"))
    if not amendment_text.startswith("에", cursor):
        return None
    context = _scoped_insertion_context_article(amendment_text, start)
    if context is None:
        return None
    parent_text, parent = context
    cursor = _skip_space(amendment_text, cursor + 1)
    child_reference = _scan_component_reference(amendment_text, cursor)
    if child_reference is None:
        return None
    child_text, cursor = child_reference
    child_value = _parse_component_value(child_text)
    if child_value is None:
        return None
    child_kind, child_label = child_value
    if child_kind == "항":
        target = KoreanQuotedTarget(
            article=parent.article,
            article_variant=parent.article_variant,
            paragraph=child_label,
        )
    elif child_kind == "호":
        target = KoreanQuotedTarget(
            article=parent.article,
            article_variant=parent.article_variant,
            paragraph=parent.paragraph,
            item=child_label,
        )
    else:
        return None
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if amendment_text.startswith("다음과", cursor):
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("신설한다", cursor):
        return None
    cursor += len("신설한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return parent_text, child_text, target, _skip_space(amendment_text, cursor), cursor


def _scoped_insertion_header_any(
    amendment_text: str,
    start: int,
) -> tuple[tuple[str, str, KoreanQuotedTarget, int, int], bool] | None:
    """Return one scoped-insertion header and whether it used ``동조``."""

    explicit = _scoped_insertion_header(amendment_text, start)
    if explicit is not None:
        return explicit, False
    shorthand = _scoped_insertion_shorthand_header(amendment_text, start)
    if shorthand is not None:
        return shorthand, True
    return None


def _scoped_insertion_range_header(
    amendment_text: str,
    start: int,
) -> tuple[str, str, KoreanQuotedTarget, KoreanQuotedTarget, int, int, bool] | None:
    """Scan one explicit or context-resolved child insertion range header."""

    inferred = amendment_text.startswith("동조", start)
    if inferred:
        cursor = _skip_space(amendment_text, start + len("동조"))
        if not amendment_text.startswith("에", cursor):
            return None
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            return None
        parent_text, parent = context
        cursor = _skip_space(amendment_text, cursor + len("에"))
    else:
        parent_reference = _scan_target_reference(amendment_text, start)
        if parent_reference is None:
            return None
        parent_text, cursor = parent_reference
        parent = _parse_target(parent_text)
        if parent is None:
            return None
        cursor = _skip_space(amendment_text, cursor)
        if not amendment_text.startswith("에", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("에"))
    first_reference = _scan_component_reference(amendment_text, cursor)
    if first_reference is None:
        return None
    first_text, cursor = first_reference
    first_target = _target_with_component(parent, first_text)
    if first_target is None:
        return None
    cursor = _skip_space(amendment_text, cursor)
    connector = next(
        (candidate for candidate in ("내지", "부터") if amendment_text.startswith(candidate, cursor)),
        None,
    )
    if connector is None:
        return None
    cursor = _skip_space(amendment_text, cursor + len(connector))
    last_reference = _scan_component_reference(amendment_text, cursor)
    if last_reference is None:
        return None
    last_text, cursor = last_reference
    last_target = _target_with_component(parent, last_text)
    if last_target is None or _expand_scoped_numeric_range(first_target, last_target) is None:
        return None
    cursor = _skip_space(amendment_text, cursor)
    if amendment_text.startswith("까지", cursor):
        cursor = _skip_space(amendment_text, cursor + len("까지"))
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if amendment_text.startswith("각각", cursor):
        cursor = _skip_space(amendment_text, cursor + len("각각"))
    if amendment_text.startswith("다음과", cursor):
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("신설한다", cursor):
        return None
    cursor += len("신설한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return (
        parent_text,
        amendment_text[start:cursor],
        first_target,
        last_target,
        _skip_space(amendment_text, cursor),
        cursor,
        inferred,
    )


def _scoped_insertion_range_header_starts(text: str) -> tuple[int, ...]:
    """Return source starts whose complete range header is typed."""

    starts = {
        anchor.start()
        for anchor in _ARTICLE_ANCHOR_RE.finditer(text)
        if _scoped_insertion_range_header(text, anchor.start()) is not None
    }
    cursor = 0
    while True:
        candidate = text.find("동조", cursor)
        if candidate < 0:
            break
        if _scoped_insertion_range_header(text, candidate) is not None:
            starts.add(candidate)
        cursor = candidate + len("동조")
    return tuple(sorted(starts))


@dataclass(frozen=True, slots=True)
class _ScopedInsertionGroupHeader:
    """Typed header for a finite same-parent child insertion list."""

    parent_text: str
    target_text: str
    targets: tuple[KoreanQuotedTarget, ...]
    body_start: int
    header_end: int
    inferred_context: bool = False


def _scoped_child_parent_key(target: KoreanQuotedTarget) -> tuple[str, str, str | None, str | None]:
    """Return the typed parent identity for one child target."""

    if target.subitem is not None:
        return (
            target.article,
            target.article_variant,
            target.paragraph,
            target.item,
        )
    if target.item is not None:
        return (target.article, target.article_variant, target.paragraph, None)
    return (target.article, target.article_variant, None, None)


def _scoped_insertion_group_header(
    amendment_text: str,
    start: int,
) -> _ScopedInsertionGroupHeader | None:
    """Scan ``...에 제N호 및 제M호를 각각 ... 신설한다``.

    The parent and every child are resolved structurally.  Context shorthand
    is admitted only through the existing typed article-antecedent resolver;
    a component list with mixed depths or parents remains a residual.
    """

    inferred_context = False
    if amendment_text.startswith("동조", start) or amendment_text.startswith("같은", start):
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            return None
        parent_text, article_parent = context
        if amendment_text.startswith("동조", start):
            cursor = _skip_space(amendment_text, start + len("동조"))
        else:
            cursor = _skip_space(amendment_text, start + len("같은"))
            if not amendment_text.startswith("조", cursor):
                return None
            cursor = _skip_space(amendment_text, cursor + len("조"))
        if amendment_text.startswith("에", cursor):
            parent = article_parent
            cursor = _skip_space(amendment_text, cursor + len("에"))
        else:
            parent_component = _scan_component_reference(amendment_text, cursor)
            if parent_component is None:
                return None
            parent_component_text, cursor = parent_component
            parent = _target_with_component(article_parent, parent_component_text)
            if parent is None:
                return None
            cursor = _skip_space(amendment_text, cursor)
            if not amendment_text.startswith("에", cursor):
                return None
            cursor = _skip_space(amendment_text, cursor + len("에"))
        inferred_context = True
    else:
        parent_reference = _scan_target_reference(amendment_text, start)
        if parent_reference is None:
            return None
        parent_text, cursor = parent_reference
        parent = _parse_target(parent_text)
        if parent is None:
            return None
        cursor = _skip_space(amendment_text, cursor)
        if not amendment_text.startswith("에", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("에"))

    first_component = _scan_component_reference(amendment_text, cursor)
    if first_component is None:
        return None
    first_text, cursor = first_component
    first_target = _target_with_component(parent, first_text)
    if first_target is None:
        return None
    targets = [first_target]
    cursor = _skip_space(amendment_text, cursor)
    separators = ("및", ",", "·", "ㆍ")
    while True:
        separator = next(
            (candidate for candidate in separators if amendment_text.startswith(candidate, cursor)),
            None,
        )
        if separator is None:
            break
        cursor = _skip_space(amendment_text, cursor + len(separator))
        component = _scan_component_reference(amendment_text, cursor)
        if component is None:
            return None
        component_text, cursor = component
        target = _target_with_component(parent, component_text)
        if target is None:
            return None
        if (
            target.article != first_target.article
            or target.article_variant != first_target.article_variant
            or _scoped_child_parent_key(target) != _scoped_child_parent_key(first_target)
        ):
            return None
        targets.append(target)
        cursor = _skip_space(amendment_text, cursor)
    if len(targets) < 2 or len(set(targets)) != len(targets):
        return None
    target_list_end = cursor
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("각각", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("각각"))
    if amendment_text.startswith("다음과", cursor):
        cursor = _skip_space(amendment_text, cursor + len("다음과"))
        if not amendment_text.startswith("같이", cursor):
            return None
        cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("신설한다", cursor):
        return None
    cursor += len("신설한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return _ScopedInsertionGroupHeader(
        parent_text=parent_text,
        target_text=amendment_text[start:target_list_end],
        targets=tuple(targets),
        body_start=_skip_space(amendment_text, cursor),
        header_end=cursor,
        inferred_context=inferred_context,
    )


def _scoped_insertion_group_header_starts(text: str) -> tuple[int, ...]:
    """Return source starts whose insertion-list header is structurally typed."""

    starts = {
        match.start()
        for match in _SCOPED_INSERTION_GROUP_PREFILTER_RE.finditer(text)
    }
    # The bounded classifier can begin at an earlier article in a sentence
    # (``제2조제1호를 ... 하고, 같은 조에 ...``).  Route each typed anchor
    # separately so a later context shorthand cannot disappear inside that
    # prefilter span.
    for match in _SCOPED_INSERTION_GROUP_PREFILTER_RE.finditer(text):
        cursor = match.start()
        while cursor < match.end():
            candidate = text.find("제", cursor, match.end())
            if candidate < 0:
                break
            if _scoped_insertion_group_header(text, candidate) is not None:
                starts.add(candidate)
            cursor = candidate + 1
    cursor = 0
    while True:
        candidate = text.find("동조", cursor)
        if candidate < 0:
            break
        starts.add(candidate)
        cursor = candidate + len("동조")
    cursor = 0
    while True:
        candidate = text.find("같은 조", cursor)
        if candidate < 0:
            break
        starts.add(candidate)
        cursor = candidate + len("같은 조")
    return tuple(
        sorted(start for start in starts if _scoped_insertion_group_header(text, start) is not None)
    )


def _parse_component_value(component_text: str) -> tuple[str, str] | None:
    """Return the typed suffix and label from one ``제N항/호/목`` component."""

    cursor = 0
    if not component_text.startswith("제", cursor):
        return None
    cursor += 1
    digits = _digits(component_text, cursor, 3)
    if digits is None:
        return None
    value, cursor = digits
    suffix = next(
        (
            candidate
            for candidate in ("항", "호", "목")
            if component_text.startswith(candidate, cursor)
        ),
        None,
    )
    if suffix is None:
        return None
    cursor += len(suffix)
    if component_text.startswith("의", cursor):
        variant = _digits(component_text, cursor + 1, 2)
        if variant is None:
            return None
        value = f"{value}의{variant[0]}"
        cursor = variant[1]
    if cursor != len(component_text):
        return None
    return suffix, value


def _target_with_component(
    base: KoreanQuotedTarget,
    component_text: str,
) -> KoreanQuotedTarget | None:
    """Attach one shorthand child component to a typed target context."""

    component = _parse_component_value(component_text)
    if component is None:
        return None
    kind, label = component
    if kind == "항":
        if base.paragraph is not None or base.item is not None or base.subitem is not None:
            return None
        return KoreanQuotedTarget(
            article=base.article,
            article_variant=base.article_variant,
            paragraph=label,
        )
    if kind == "호":
        if base.item is not None or base.subitem is not None:
            return None
        return KoreanQuotedTarget(
            article=base.article,
            article_variant=base.article_variant,
            paragraph=base.paragraph,
            item=label,
        )
    if base.item is None or base.subitem is not None:
        return None
    return KoreanQuotedTarget(
        article=base.article,
        article_variant=base.article_variant,
        paragraph=base.paragraph,
        item=base.item,
        subitem=label,
    )


def _component_context_for_target(
    target: KoreanQuotedTarget,
    kind: str,
) -> KoreanQuotedTarget:
    """Keep only the parent levels needed by one shorthand component."""

    return KoreanQuotedTarget(
        article=target.article,
        article_variant=target.article_variant,
        paragraph=target.paragraph if kind in {"호", "목"} else None,
        item=target.item if kind == "목" else None,
    )


def _expand_scoped_numeric_range(
    first: KoreanQuotedTarget,
    last: KoreanQuotedTarget,
) -> tuple[KoreanQuotedTarget, ...] | None:
    """Expand a same-parent numeric child range with an owned rule boundary."""

    if first.article != last.article or first.article_variant != last.article_variant:
        return None
    if first.paragraph is not None and first.item is None and first.subitem is None:
        if (
            last.paragraph is None
            or last.item is not None
            or last.subitem is not None
        ):
            return None
        labels = (first.paragraph, last.paragraph)
        kind = "항"
    elif first.item is not None and first.subitem is None:
        if (
            last.paragraph != first.paragraph
            or last.item is None
            or last.subitem is not None
        ):
            return None
        labels = (first.item, last.item)
        kind = "호"
    elif first.subitem is not None:
        if (
            last.paragraph != first.paragraph
            or last.item != first.item
            or last.subitem is None
        ):
            return None
        labels = (first.subitem, last.subitem)
        kind = "목"
    else:
        return None
    if not all(label.isdigit() for label in labels):
        return None
    start, end = (int(label) for label in labels)
    if start > end or end - start > 100:
        return None
    targets: list[KoreanQuotedTarget] = []
    for value in range(start, end + 1):
        target = _target_with_component(
            _component_context_for_target(first, kind), f"제{value}{kind}"
        )
        if target is None:
            return None
        targets.append(target)
    return tuple(targets)


def _expand_article_numeric_range(
    first: KoreanQuotedTarget,
    last: KoreanQuotedTarget,
) -> tuple[KoreanQuotedTarget, ...] | None:
    """Expand a bounded bare-article range with an owned rule boundary."""

    if (
        first.article_variant
        or last.article_variant
        or first.paragraph is not None
        or first.item is not None
        or first.subitem is not None
        or last.paragraph is not None
        or last.item is not None
        or last.subitem is not None
    ):
        return None
    if not first.article.isdigit() or not last.article.isdigit():
        return None
    start, end = int(first.article), int(last.article)
    if start > end or end - start > 100:
        return None
    return tuple(KoreanQuotedTarget(article=str(value)) for value in range(start, end + 1))


def _scoped_insertion_boundaries(amendment_text: str) -> tuple[int, ...]:
    starts = {
        anchor.start()
        for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text)
        if _scoped_insertion_header_any(amendment_text, anchor.start()) is not None
    }
    starts.update(
        match.start()
        for match in _SCOPED_INSERTION_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
        if _scoped_insertion_header_any(amendment_text, match.start()) is not None
    )
    starts.update(_scoped_insertion_range_header_starts(amendment_text))
    starts.update(_scoped_insertion_group_header_starts(amendment_text))
    return tuple(sorted(starts))


def _find_scoped_insertion_body_marker(
    text: str,
    start: int,
    end: int,
    target: KoreanQuotedTarget,
) -> int | None:
    """Find the next exact child opener at a source boundary.

    Paragraph bodies are commonly followed by numbered *items*.  A plain
    ``3.`` inside paragraph 2 is therefore not an opener for paragraph 3;
    only the paragraph's circled ordinal (``③``) owns that boundary.  Keep
    this distinction in the source parser so a nested item cannot steal a
    sibling paragraph's payload.
    """

    def exact_opener_end(candidate: int) -> int | None:
        opener_end = _child_body_opener_end(text[candidate:end], target)
        if opener_end is None:
            return None
        # A paragraph target is represented by a circled paragraph marker in
        # the Korean detail corpus.  The variant form (``2의2``) has its own
        # explicit source ordinal and remains admissible through the common
        # scanner below.
        if target.paragraph is not None and target.item is None and target.subitem is None:
            label = target.paragraph
            if "의" in label:
                return opener_end if text.startswith(label, candidate) else None
            if not label.isdigit() or not 1 <= int(label) <= 20:
                return None
            circled = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
            return opener_end if text.startswith(circled[int(label) - 1], candidate) else None
        return opener_end

    for candidate in range(start, end):
        if candidate > start and text[candidate - 1] not in " .\t\r\n":
            continue
        if exact_opener_end(candidate) is not None:
            return candidate
    return None


def _scoped_insertion_range_body_texts(
    text: str,
    start: int,
    end: int,
    targets: tuple[KoreanQuotedTarget, ...],
) -> tuple[str, ...] | None:
    """Split a bounded range body at its owned child ordinals."""

    cursor = _skip_space(text, start)
    segments: list[str] = []
    for index, target in enumerate(targets):
        marker_end = _child_body_opener_end(text[cursor:end], target)
        if marker_end is None:
            return None
        if index + 1 < len(targets):
            next_marker = _find_scoped_insertion_body_marker(
                text,
                cursor + marker_end,
                end,
                targets[index + 1],
            )
            if next_marker is None:
                return None
            segment_end = next_marker
        else:
            segment_end = end
        segment = text[cursor:segment_end].strip()
        local_marker_end = _child_body_opener_end(segment, target)
        if not segment or local_marker_end is None:
            return None
        remainder = segment[local_marker_end:]
        if (
            _has_nested_child_marker(remainder)
            and _structured_scoped_payload(segment, target) is None
        ) or any(marker in remainder for marker in ("[별표", "[별지")):
            return None
        segments.append(segment)
        cursor = _skip_space(text, segment_end)
    return tuple(segments)


def _scoped_replacement_group_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan finite same-parent child replacement groups."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = tuple(
        sorted(
            set(_article_operation_boundaries(amendment_text))
            | set(_scoped_operation_boundaries(amendment_text))
            | set(_scoped_insertion_boundaries(amendment_text))
        )
    )
    for start in _scoped_replacement_group_header_starts(amendment_text):
        header = _scoped_replacement_group_header(amendment_text, start)
        if header is None:
            continue
        boundary_index = bisect_right(operation_boundaries, header.body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", header.body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _scoped_insertion_range_body_texts(
            amendment_text,
            header.body_start,
            body_end,
            header.targets,
        )
        if body_texts is None:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=header.target_text,
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=header.targets,
                    distribution=KoreanTargetDistribution.EXPLICIT_EACH,
                ),
                payload_texts=body_texts,
                family="scoped_replacement_group",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_replacement_range_header(
    amendment_text: str,
    start: int,
) -> tuple[KoreanQuotedTarget, KoreanQuotedTarget, int, bool] | None:
    """Scan one explicit/context child range followed by ``각각 ... 한다``."""

    inferred = amendment_text.startswith(("동조", "같은"), start)
    parent: KoreanQuotedTarget
    if inferred:
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            return None
        _parent_text, parent = context
        if amendment_text.startswith("동조", start):
            cursor = _skip_space(amendment_text, start + len("동조"))
        else:
            cursor = _skip_space(amendment_text, start + len("같은"))
            if not amendment_text.startswith("조", cursor):
                return None
            cursor = _skip_space(amendment_text, cursor + len("조"))
        first_reference = _scan_component_reference(amendment_text, cursor)
        if first_reference is None:
            return None
        first_text, cursor = first_reference
        first_target = _target_with_component(parent, first_text)
        if first_target is None:
            return None
    else:
        first_reference = _scan_target_reference(amendment_text, start)
        if first_reference is None:
            return None
        first_text, cursor = first_reference
        first_target = _parse_target(first_text)
        if first_target is None or not any(
            value is not None
            for value in (first_target.paragraph, first_target.item, first_target.subitem)
        ):
            return None
        parent = _component_context_for_target(
            first_target,
            "목" if first_target.subitem is not None else "호" if first_target.item is not None else "항",
        )
    cursor = _skip_space(amendment_text, cursor)
    connector = next(
        (candidate for candidate in ("내지", "부터") if amendment_text.startswith(candidate, cursor)),
        None,
    )
    if connector is None:
        return None
    cursor = _skip_space(amendment_text, cursor + len(connector))
    last_reference = _scan_component_reference(amendment_text, cursor)
    if last_reference is None:
        return None
    last_text, cursor = last_reference
    last_target = _target_with_component(parent, last_text)
    if last_target is None or _expand_scoped_numeric_range(first_target, last_target) is None:
        return None
    cursor = _skip_space(amendment_text, cursor)
    if amendment_text.startswith("까지", cursor):
        cursor = _skip_space(amendment_text, cursor + len("까지"))
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("각각", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("각각"))
    if not amendment_text.startswith("다음과", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("다음과"))
    if not amendment_text.startswith("같이", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("한다", cursor):
        return None
    cursor += len("한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return first_target, last_target, _skip_space(amendment_text, cursor), inferred


def _scoped_replacement_range_header_starts(text: str) -> tuple[int, ...]:
    """Return starts whose scoped replacement range header is typed."""

    starts: set[int] = set()
    for anchor in _ARTICLE_ANCHOR_RE.finditer(text):
        if _scoped_replacement_range_header(text, anchor.start()) is not None:
            starts.add(anchor.start())
    cursor = 0
    while True:
        candidate = min(
            (position for marker in ("동조", "같은 조") if (position := text.find(marker, cursor)) >= 0),
            default=-1,
        )
        if candidate < 0:
            break
        if _scoped_replacement_range_header(text, candidate) is not None:
            starts.add(candidate)
        cursor = candidate + 1
    return tuple(sorted(starts))


def _scoped_replacement_range_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan bounded same-parent child replacement ranges."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = tuple(
        sorted(
            set(_article_operation_boundaries(amendment_text))
            | set(_scoped_operation_boundaries(amendment_text))
            | set(_scoped_insertion_boundaries(amendment_text))
        )
    )
    prefilter_matches = tuple(_SCOPED_REPLACEMENT_RANGE_PREFILTER_RE.finditer(amendment_text))
    for start in _scoped_replacement_range_header_starts(amendment_text):
        if not any(match.start() <= start < match.end() for match in prefilter_matches):
            continue
        header = _scoped_replacement_range_header(amendment_text, start)
        if header is None:
            continue
        first_target, last_target, body_start, inferred = header
        targets = _expand_scoped_numeric_range(first_target, last_target)
        if targets is None or len(targets) < 2:
            continue
        boundary_index = bisect_right(operation_boundaries, body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _scoped_insertion_range_body_texts(
            amendment_text,
            body_start,
            body_end,
            targets,
        )
        if body_texts is None:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start:body_start],
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=targets,
                    distribution=KoreanTargetDistribution.RANGE_EACH,
                ),
                payload_texts=body_texts,
                family="scoped_replacement_range",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_insertion_range_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan bounded same-parent child insertion ranges."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = tuple(
        sorted(
            set(_article_operation_boundaries(amendment_text))
            | set(_scoped_operation_boundaries(amendment_text))
            | set(_scoped_insertion_boundaries(amendment_text))
        )
    )
    for start in _scoped_insertion_range_header_starts(amendment_text):
        header = _scoped_insertion_range_header(amendment_text, start)
        if header is None:
            continue
        parent_text, header_text, first_target, last_target, body_start, header_end, inferred = header
        del parent_text, header_text, header_end, inferred
        targets = _expand_scoped_numeric_range(first_target, last_target)
        if targets is None or len(targets) < 2:
            continue
        boundary_index = bisect_right(operation_boundaries, body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _scoped_insertion_range_body_texts(
            amendment_text,
            body_start,
            body_end,
            targets,
        )
        if body_texts is None:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start:body_start],
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=targets,
                    distribution=KoreanTargetDistribution.RANGE_EACH,
                ),
                payload_texts=body_texts,
                family="scoped_insertion_range",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_insertion_group_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan finite same-parent child insertion lists."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = tuple(
        sorted(
            set(_article_operation_boundaries(amendment_text))
            | set(_scoped_operation_boundaries(amendment_text))
            | set(_scoped_insertion_boundaries(amendment_text))
        )
    )
    for start in _scoped_insertion_group_header_starts(amendment_text):
        header = _scoped_insertion_group_header(amendment_text, start)
        if header is None:
            continue
        boundary_index = bisect_right(operation_boundaries, header.body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", header.body_start)
        omission_boundary = _next_editorial_omission_boundary(
            amendment_text, header.body_start
        )
        for candidate in (editorial_boundary, omission_boundary):
            if candidate is not None and candidate >= 0 and (
                boundary is None or candidate < boundary
            ):
                boundary = candidate
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _scoped_insertion_range_body_texts(
            amendment_text,
            header.body_start,
            body_end,
            header.targets,
        )
        if body_texts is None:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=header.target_text,
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=header.targets,
                    distribution=KoreanTargetDistribution.EXPLICIT_EACH,
                ),
                payload_texts=body_texts,
                family="scoped_insertion_group",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_insertion_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan complete flat single-child insertion source spans."""

    occurrences: list[_TargetOccurrence] = []
    prefilter_matches = tuple(_SCOPED_INSERTION_PREFILTER_RE.finditer(amendment_text))
    shorthand_prefilter_matches = tuple(
        _SCOPED_INSERTION_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
    )
    operation_boundaries = tuple(
        sorted(
            set(_article_operation_boundaries(amendment_text))
            | set(_scoped_operation_boundaries(amendment_text))
            | set(_scoped_insertion_boundaries(amendment_text))
            | {occurrence.start for occurrence in _article_repeal_occurrences(amendment_text)}
            | {occurrence.start for occurrence in _scoped_repeal_occurrences(amendment_text)}
        )
    )
    starts = set(_scoped_insertion_header_starts(amendment_text))
    for start in starts:
        if not any(match.start() <= start < match.end() for match in prefilter_matches) and not any(
            match.start() <= start < match.end() for match in shorthand_prefilter_matches
        ):
            continue
        header_result = _scoped_insertion_header_any(amendment_text, start)
        if header_result is None:
            continue
        header, _inferred = header_result
        _parent_text, child_text, target, body_start, _header_end = header
        boundary_index = bisect_right(operation_boundaries, body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", body_start)
        omission_boundary = _next_editorial_omission_boundary(amendment_text, body_start)
        for candidate in (editorial_boundary, omission_boundary):
            if candidate is not None and candidate >= 0 and (
                boundary is None or candidate < boundary
            ):
                boundary = candidate
        end = boundary if boundary is not None else len(amendment_text)
        body_text = amendment_text[body_start:end].strip()
        opener_end = _child_body_opener_end(body_text, target)
        if not body_text or opener_end is None:
            continue
        if (
            _has_nested_child_marker(body_text[opener_end:])
            and _structured_scoped_payload(body_text, target) is None
        ) or any(marker in body_text for marker in ("[별표", "[별지")):
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=child_text,
                end=body_start + len(body_text),
                family="scoped_insertion",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _article_insertion_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan complete whole-article insertion source spans.

    Paragraph-only bodies are admitted through the same bounded typed parser
    used by replacement payloads; nested item/table forms remain residuals.
    """

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = _article_operation_boundaries(amendment_text)
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        header = _article_insertion_header(amendment_text, anchor.start())
        if header is None:
            continue
        target_text, body_start, _header_end = header
        boundary_index = bisect_right(operation_boundaries, body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        end = boundary if boundary is not None else len(amendment_text)
        body_text = amendment_text[body_start:end]
        target = _parse_target(target_text)
        if target is None:
            continue
        if any(marker in body_text for marker in _ARTICLE_PARAGRAPH_MARKERS) and (
            _structured_article_payload(body_text, target) is None
        ):
            continue
        occurrences.append(
            _TargetOccurrence(
                start=anchor.start(),
                target_text=target_text,
                end=end,
                family="article_insertion",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(prior.start <= occurrence.start < prior.end for prior in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scoped_insertion_header_starts(amendment_text: str) -> tuple[int, ...]:
    """Return exact scoped-insertion headers owned by the source grammar.

    The broad classifier may span a citation (for example ``제27조제2항부터
    제4항까지``) and a later, unrelated ``신설한다`` clause.  Counting that
    span as a range/group target would create a false blocking residual.  The
    typed header scanner is the ownership boundary: it still retains a
    malformed body for a real header, while citation-only overlap has no
    candidate start and is not treated as an operation.
    """

    prefilter_matches = tuple(_SCOPED_INSERTION_PREFILTER_RE.finditer(amendment_text))
    shorthand_prefilter_matches = tuple(
        _SCOPED_INSERTION_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
    )
    starts: set[int] = set()
    for match in (*prefilter_matches, *shorthand_prefilter_matches):
        if _scoped_insertion_header_any(amendment_text, match.start()) is not None:
            starts.add(match.start())
        # The bounded classifier may begin at an earlier article in a
        # sentence (for example a preamble amendment followed by
        # ``제32조에 제6항``).  Route every later exact header separately;
        # the typed header, not the prefilter span, owns the start boundary.
        cursor = match.start()
        while cursor < match.end():
            candidate = amendment_text.find("제", cursor, match.end())
            if candidate < 0:
                break
            if _scoped_insertion_header_any(amendment_text, candidate) is not None:
                starts.add(candidate)
            cursor = candidate + 1
    for match in shorthand_prefilter_matches:
        if _scoped_insertion_header_any(amendment_text, match.start()) is not None:
            starts.add(match.start())
    return tuple(sorted(starts))


def _article_insertion_group_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan finite coordinated bare-article insertion source spans."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = _article_operation_boundaries(amendment_text)
    for start in _article_insertion_group_header_starts(amendment_text):
        header = _article_insertion_group_header(amendment_text, start)
        if header is None:
            continue
        boundary_index = bisect_right(operation_boundaries, header.body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", header.body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _article_insertion_group_body_texts(
            amendment_text,
            header.body_start,
            body_end,
            header.targets,
        )
        if body_texts is None:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=header.target_text,
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=header.targets,
                    distribution=header.distribution,
                ),
                payload_texts=body_texts,
                family="article_insertion_group",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _article_insertion_range_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan bounded numeric article insertion ranges."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = _article_operation_boundaries(amendment_text)
    for start in _article_insertion_range_header_starts(amendment_text):
        header = _article_range_group_header(amendment_text, start, insertion=True)
        if header is None:
            continue
        boundary_index = bisect_right(operation_boundaries, header.body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", header.body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _article_insertion_group_body_texts(
            amendment_text,
            header.body_start,
            body_end,
            header.targets,
        )
        if body_texts is None:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=header.target_text,
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=header.targets,
                    distribution=KoreanTargetDistribution.RANGE_EACH,
                ),
                payload_texts=body_texts,
                family="article_insertion_range",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


@dataclass(frozen=True, slots=True)
class _ArticleReplacementGroupHeader:
    """Typed header for a finite coordinated bare-article replacement list."""

    target_text: str
    targets: tuple[KoreanQuotedTarget, ...]
    body_start: int
    header_end: int


def _article_replacement_group_header(
    amendment_text: str,
    start: int,
) -> _ArticleReplacementGroupHeader | None:
    """Scan ``제N조 및 제M조를 각각 다음과 같이 한다``."""

    first_reference = _scan_article_reference(amendment_text, start)
    if first_reference is None:
        return None
    first_text, cursor = first_reference
    first_target = _parse_target(first_text)
    if first_target is None or any(
        value is not None
        for value in (first_target.paragraph, first_target.item, first_target.subitem)
    ):
        return None
    targets = [first_target]
    cursor = _skip_space(amendment_text, cursor)
    while True:
        separator = next(
            (
                candidate
                for candidate in ("및", ",", "·", "ㆍ")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if separator is None:
            break
        cursor = _skip_space(amendment_text, cursor + len(separator))
        reference = _scan_article_reference(amendment_text, cursor)
        if reference is None:
            return None
        target_text, cursor = reference
        target = _parse_target(target_text)
        if target is None or any(
            value is not None for value in (target.paragraph, target.item, target.subitem)
        ):
            return None
        targets.append(target)
        cursor = _skip_space(amendment_text, cursor)
    if len(targets) < 2 or len(set(targets)) != len(targets):
        return None
    target_list_end = cursor
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return None
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("각각", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("각각"))
    if not amendment_text.startswith("다음과", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("다음과"))
    if not amendment_text.startswith("같이", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("같이"))
    if not amendment_text.startswith("한다", cursor):
        return None
    cursor += len("한다")
    if cursor < len(amendment_text) and amendment_text[cursor] == ".":
        cursor += 1
    return _ArticleReplacementGroupHeader(
        target_text=amendment_text[start:target_list_end],
        targets=tuple(targets),
        body_start=_skip_space(amendment_text, cursor),
        header_end=cursor,
    )


def _article_replacement_group_header_starts(text: str) -> tuple[int, ...]:
    """Return prefiltered starts whose article replacement group is typed."""

    starts: set[int] = set()
    for match in _ARTICLE_REPLACEMENT_GROUP_PREFILTER_RE.finditer(text):
        if _article_replacement_group_header(text, match.start()) is not None:
            starts.add(match.start())
            continue
        cursor = match.start()
        while cursor < match.end():
            candidate = text.find("제", cursor, match.end())
            if candidate < 0:
                break
            if _article_replacement_group_header(text, candidate) is not None:
                starts.add(candidate)
            cursor = candidate + 1
    return tuple(sorted(starts))


def _article_replacement_group_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan complete flat coordinated bare-article replacement spans."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = _article_operation_boundaries(amendment_text)
    for start in _article_replacement_group_header_starts(amendment_text):
        header = _article_replacement_group_header(amendment_text, start)
        if header is None:
            continue
        boundary_index = bisect_right(operation_boundaries, header.body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", header.body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _article_insertion_group_body_texts(
            amendment_text,
            header.body_start,
            body_end,
            header.targets,
        )
        if body_texts is None or any(
            marker in body_text for body_text in body_texts for marker in _ARTICLE_PARAGRAPH_MARKERS
        ):
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=header.target_text,
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=header.targets,
                    distribution=KoreanTargetDistribution.EXPLICIT_EACH,
                ),
                payload_texts=body_texts,
                family="article_replacement_group",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _article_replacement_range_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan bounded numeric article replacement ranges."""

    occurrences: list[_TargetOccurrence] = []
    operation_boundaries = _article_operation_boundaries(amendment_text)
    for start in _article_replacement_range_header_starts(amendment_text):
        header = _article_range_group_header(amendment_text, start, insertion=False)
        if header is None:
            continue
        boundary_index = bisect_right(operation_boundaries, header.body_start)
        boundary = (
            operation_boundaries[boundary_index]
            if boundary_index < len(operation_boundaries)
            else None
        )
        editorial_boundary = amendment_text.find("부칙", header.body_start)
        if editorial_boundary >= 0 and (boundary is None or editorial_boundary < boundary):
            boundary = editorial_boundary
        body_end = boundary if boundary is not None else len(amendment_text)
        body_texts = _article_insertion_group_body_texts(
            amendment_text,
            header.body_start,
            body_end,
            header.targets,
        )
        if body_texts is None:
            continue
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=header.target_text,
                end=body_end,
                target_set=KoreanQuotedTargetSet(
                    targets=header.targets,
                    distribution=KoreanTargetDistribution.RANGE_EACH,
                ),
                payload_texts=body_texts,
                family="article_replacement_range",
            )
        )
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(existing.start <= occurrence.start < existing.end for existing in retained):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _scan_component_reference(text: str, start: int) -> tuple[str, int] | None:
    """Scan a shorthand component (``제2항``) after a middle-dot separator."""

    cursor = start
    if not text.startswith("제", cursor):
        return None
    cursor += 1
    digits = _digits(text, cursor, 3)
    if digits is None:
        return None
    cursor = digits[1]
    suffix = next(
        (candidate for candidate in ("항", "호", "목") if text.startswith(candidate, cursor)),
        None,
    )
    if suffix is None:
        return None
    cursor += len(suffix)
    if text.startswith("의", cursor):
        cursor += 1
        variant = _digits(text, cursor, 2)
        if variant is None:
            return None
        cursor = variant[1]
    return text[start:cursor], cursor


def _target_group_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan explicit comma/``및`` target lists ending at one ``중``.

    This is a source-language recognizer, not a replay predicate.  It accepts
    only full target references plus the narrow middle-dot shorthand whose
    inherited article is unambiguous.  Ranges (``내지``), qualifiers, and
    prose are left for typed residuals instead of guessed expansion.
    """

    occurrences: list[_TargetOccurrence] = []
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        first = _scan_target_reference(amendment_text, anchor.start())
        if first is None:
            continue
        first_text, cursor = first
        targets: list[KoreanQuotedTarget] = []
        first_target = _parse_target(first_text)
        if first_target is None:
            continue
        targets.append(first_target)
        inferred_context = False
        cursor = _skip_space(amendment_text, cursor)
        while True:
            if amendment_text.startswith("중", cursor):
                if len(targets) < 2:
                    break
                end = _skip_space(amendment_text, cursor + len("중"))
                target_text = amendment_text[anchor.start() : cursor]
                if len(set(targets)) != len(targets):
                    # Preserve the whole occupied span as an unparsed typed
                    # residual.  Do not let the later single-target scanner
                    # replay only the final member of a duplicate list.
                    occurrences.append(
                        _TargetOccurrence(
                            start=anchor.start(),
                            target_text=target_text,
                            end=end,
                        )
                    )
                    break
                target_set = KoreanQuotedTargetSet(targets=tuple(targets))
                occurrences.append(
                    _TargetOccurrence(
                        start=anchor.start(),
                        target_text=target_text,
                        end=end,
                        target_set=target_set,
                        family=(
                            "quoted_replacement_target_group_shorthand"
                            if inferred_context
                            else "quoted_replacement"
                        ),
                    )
                )
                break
            separator = ""
            for candidate in (",", "·", "ㆍ", "및", "와", "과"):
                if amendment_text.startswith(candidate, cursor):
                    separator = candidate
                    cursor = _skip_space(amendment_text, cursor + len(candidate))
                    break
            if not separator:
                break
            reference = _scan_target_reference(amendment_text, cursor)
            if reference is None and amendment_text.startswith("동조", cursor):
                # A mixed target list may state the article once and then
                # use ``동조`` for later child components.  Resolve that
                # anaphor only through the explicit first article and keep
                # the context inference visible on the typed occurrence.
                article_parent = KoreanQuotedTarget(
                    article=first_target.article,
                    article_variant=first_target.article_variant,
                )
                shorthand = _scan_shorthand_target(
                    amendment_text,
                    cursor + len("동조"),
                    article_parent,
                )
                if shorthand is not None:
                    target, target_end = shorthand
                    targets.append(target)
                    inferred_context = True
                    cursor = _skip_space(amendment_text, target_end)
                    continue
            if reference is None and separator in {"·", "ㆍ"}:
                component = _scan_component_reference(amendment_text, cursor)
                if component is not None:
                    component_text, component_end = component
                    base = targets[-1]
                    component_target = _parse_target(
                        f"제{base.article}{('의' + base.article_variant) if base.article_variant else ''}조"
                        f"{component_text}"
                    )
                    if component_target is not None:
                        targets.append(component_target)
                        cursor = _skip_space(amendment_text, component_end)
                        continue
            if reference is None:
                break
            target_text, target_end = reference
            target = _parse_target(target_text)
            if target is None:
                break
            targets.append(target)
            cursor = _skip_space(amendment_text, target_end)
    ordered = sorted(occurrences, key=lambda occurrence: (occurrence.start, -occurrence.end))
    retained: list[_TargetOccurrence] = []
    for occurrence in ordered:
        if any(
            prior.start <= occurrence.start < prior.end
            for prior in retained
        ):
            continue
        retained.append(occurrence)
    return tuple(retained)


def _target_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Return structurally scanned ``제...조...중`` prefixes in source order."""

    matches: list[_TargetOccurrence] = []
    for anchor in _ARTICLE_ANCHOR_RE.finditer(amendment_text):
        scanned = _scan_target_prefix(amendment_text, anchor.start())
        if scanned is None:
            continue
        target_text, end = scanned
        matches.append(_TargetOccurrence(start=anchor.start(), target_text=target_text, end=end))
    return tuple(matches)


def _scan_shorthand_target(
    amendment_text: str,
    start: int,
    parent: KoreanQuotedTarget,
) -> tuple[KoreanQuotedTarget, int] | None:
    """Scan one ``동조제...`` target, including ordered child components."""

    cursor = _skip_space(amendment_text, start)
    first_component = _scan_component_reference(amendment_text, cursor)
    if first_component is None:
        return None
    component_text, cursor = first_component
    target = _target_with_component(parent, component_text)
    if target is None:
        return None
    cursor = _skip_space(amendment_text, cursor)
    while amendment_text.startswith("제", cursor):
        component = _scan_component_reference(amendment_text, cursor)
        if component is None:
            return None
        component_text, cursor = component
        target = _target_with_component(target, component_text)
        if target is None:
            return None
        cursor = _skip_space(amendment_text, cursor)
    return target, cursor


def _quoted_shorthand_group_occurrences(
    amendment_text: str,
) -> tuple[_TargetOccurrence, ...]:
    """Scan finite ``동조제... 및 제...중`` target sets.

    The article antecedent is resolved once, while each explicitly written
    child component receives its own typed target.  This is deliberately
    limited to sibling components joined by a small source-language
    separator set; ranges, prose qualifiers, and malformed lists remain
    residuals instead of being expanded by position.
    """

    occurrences: list[_TargetOccurrence] = []
    for match in _QUOTED_SHORTHAND_PREFILTER_RE.finditer(amendment_text):
        start = match.start()
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            continue
        _parent_text, parent = context
        first = _scan_shorthand_target(amendment_text, start + len("동조"), parent)
        if first is None:
            continue
        first_target, cursor = first
        targets = [first_target]
        cursor = _skip_space(amendment_text, cursor)
        while True:
            separator = next(
                (
                    candidate
                    for candidate in (",", "·", "ㆍ", "및", "와", "과")
                    if amendment_text.startswith(candidate, cursor)
                ),
                None,
            )
            if separator is None:
                break
            component_start = _skip_space(amendment_text, cursor + len(separator))
            component = _scan_component_reference(amendment_text, component_start)
            if component is None:
                break
            component_text, component_end = component
            component_value = _parse_component_value(component_text)
            if component_value is None:
                break
            component_kind, _component_label = component_value
            component_parent = _component_context_for_target(first_target, component_kind)
            target = _target_with_component(component_parent, component_text)
            if target is None:
                break
            targets.append(target)
            cursor = _skip_space(amendment_text, component_end)
        if len(targets) < 2 or len(set(targets)) != len(targets):
            continue
        if not amendment_text.startswith("중", cursor):
            continue
        end = _skip_space(amendment_text, cursor + len("중"))
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start:cursor],
                end=end,
                target_set=KoreanQuotedTargetSet(
                    targets=tuple(targets),
                    distribution=KoreanTargetDistribution.EXPLICIT_EACH,
                ),
                family="quoted_replacement_shorthand",
                resolved_target=targets[0],
            )
        )
    return tuple(occurrences)


def _quoted_shorthand_occurrences(amendment_text: str) -> tuple[_TargetOccurrence, ...]:
    """Scan ``동조제...중`` quoted clauses with typed article context."""

    group_occurrences = _quoted_shorthand_group_occurrences(amendment_text)
    group_starts = {occurrence.start for occurrence in group_occurrences}
    occurrences: list[_TargetOccurrence] = list(group_occurrences)
    for match in _QUOTED_SHORTHAND_PREFILTER_RE.finditer(amendment_text):
        start = match.start()
        if start in group_starts:
            continue
        context = _scoped_insertion_context_article(amendment_text, start)
        if context is None:
            continue
        _parent_text, parent = context
        scanned = _scan_shorthand_target(amendment_text, start + len("동조"), parent)
        if scanned is None:
            continue
        target, cursor = scanned
        if not amendment_text.startswith("중", cursor):
            continue
        end = _skip_space(amendment_text, cursor + len("중"))
        occurrences.append(
            _TargetOccurrence(
                start=start,
                target_text=amendment_text[start:cursor],
                end=end,
                family="quoted_replacement_shorthand",
                resolved_target=target,
            )
        )
    return tuple(occurrences)


def _scan_quoted_renumber_continuation(
    amendment_text: str,
    start: int,
    source: KoreanQuotedTarget,
) -> tuple[KoreanQuotedRenumber, int] | None:
    """Scan the owned ``하여 이를 제N항으로 하고`` continuation.

    Only a same-parent, same-child-kind destination is admitted.  The source
    target is already typed by the quoted-clause parser; this helper only
    recognizes the destination component and its operative ending.  Any
    broader move, range, or malformed continuation remains a parser residual.
    """

    if source.subitem is not None:
        source_kind = "목"
        parent = KoreanQuotedTarget(
            article=source.article,
            article_variant=source.article_variant,
            paragraph=source.paragraph,
            item=source.item,
        )
    elif source.item is not None:
        source_kind = "호"
        parent = KoreanQuotedTarget(
            article=source.article,
            article_variant=source.article_variant,
            paragraph=source.paragraph,
        )
    elif source.paragraph is not None:
        source_kind = "항"
        parent = KoreanQuotedTarget(
            article=source.article,
            article_variant=source.article_variant,
        )
    else:
        return None
    cursor = _skip_space(amendment_text, start)
    if not amendment_text.startswith("하여", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("하여"))
    if not amendment_text.startswith("이를", cursor):
        return None
    cursor = _skip_space(amendment_text, cursor + len("이를"))
    destination_component = _scan_component_reference(amendment_text, cursor)
    if destination_component is None:
        return None
    component_text, cursor = destination_component
    parsed_component = _parse_component_value(component_text)
    if parsed_component is None or parsed_component[0] != source_kind:
        return None
    destination = _target_with_component(parent, component_text)
    if destination is None or destination == source:
        return None
    cursor = _skip_space(amendment_text, cursor)
    particle = next(
        (
            candidate
            for candidate in ("으로", "로")
            if amendment_text.startswith(candidate, cursor)
        ),
        None,
    )
    if particle is None:
        return None
    cursor = _skip_space(amendment_text, cursor + len(particle))
    ending = next(
        (
            candidate
            for candidate in ("하고", "하며", "하되")
            if amendment_text.startswith(candidate, cursor)
        ),
        None,
    )
    if ending is None:
        return None
    end = cursor + len(ending)
    return (
        KoreanQuotedRenumber(source=source, destination=destination),
        end,
    )


def _parse_quoted_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one target prefix and its complete quoted replacement sequence."""

    target_text = occurrence.target_text
    target_start = occurrence.start
    marker = max(
        (
            amendment_text.rfind(phrase, 0, target_start)
            for phrase in _OPERATIVE_ANCHOR_PHRASES
        ),
        default=-1,
    )
    if marker < 0:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.quoted_replacement.operative_anchor_missing",
                "quoted replacement has no recognised operative amendment anchor",
                snippet=amendment_text,
            ),
        )
    target = (
        occurrence.target_set.targets[0]
        if occurrence.target_set is not None
        else occurrence.resolved_target or _parse_target(target_text)
    )
    if target is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.quoted_replacement.target_unparsed",
                "target reference is outside the canonical Korean target grammar",
                snippet=target_text,
            ),
        )
    cursor = occurrence.end
    replacements: list[KoreanQuotedReplacement] = []
    insertions: list[KoreanQuotedInsertion] = []
    continuation_replacements: list[KoreanQuotedReplacement] = []
    continuation_deletions: list[str] = []
    continuation_renumber: KoreanQuotedRenumber | None = None
    adjacent_sequence = False
    end: int | None = None
    distribution_marker = False
    replace_all_occurrences = False
    while True:
        cursor = _skip_space(amendment_text, cursor)
        old = _scan_quote(
            amendment_text,
            cursor,
            closing_follow=("을", "를", "다음에", "앞에", "뒤에"),
        )
        if old is None:
            break
        old_text, cursor = old
        cursor = _skip_space(amendment_text, cursor)
        insertion_phrase = next(
            (
                candidate
                for candidate in ("다음에", "뒤에", "앞에")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if insertion_phrase is not None:
            placement = "before" if insertion_phrase == "앞에" else "after"
            cursor = _skip_space(amendment_text, cursor + len(insertion_phrase))
            inserted = _scan_quote(amendment_text, cursor, closing_follow=("을", "를"))
            if inserted is None:
                break
            insertion_text, cursor = inserted
            cursor = _skip_space(amendment_text, cursor)
            if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
                break
            cursor = _skip_space(amendment_text, cursor + 1)
            if cursor < len(amendment_text) and amendment_text[cursor] == ",":
                cursor = _skip_space(amendment_text, cursor + 1)
            insertions.append(
                KoreanQuotedInsertion(
                    anchor_text=old_text,
                    insertion_text=insertion_text,
                    placement=placement,
                )
            )
            if amendment_text.startswith("각각", cursor):
                distribution_marker = True
                cursor = _skip_space(amendment_text, cursor + len("각각"))
            insertion_ending = next(
                (
                    candidate
                    for candidate in ("삽입한다", "삽입하고", "삽입하며", "삽입하되")
                    if amendment_text.startswith(candidate, cursor)
                ),
                None,
            )
            if insertion_ending is None:
                # A following quoted anchor continues one coordinated
                # insertion sequence.  Without that exact quote opener the
                # source remains a typed residual; do not infer a body.
                continuation_cursor = _skip_space(amendment_text, cursor)
                if (
                    continuation_cursor < len(amendment_text)
                    and amendment_text[continuation_cursor] in "\"“"
                ):
                    cursor = continuation_cursor
                    continue
                break
            if insertion_ending != "삽입한다":
                # A connective insertion ending may introduce one typed
                # replacement on the same target.  Preserve that source
                # order and let the canonical quote parser own the tail;
                # target-looking continuations remain outside this claim.
                continuation_cursor = _skip_space(
                    amendment_text,
                    cursor + len(insertion_ending),
                )
                if (
                    continuation_cursor < len(amendment_text)
                    and amendment_text[continuation_cursor] in "\"“"
                ):
                    cursor = continuation_cursor
                    continue
            target_set = occurrence.target_set
            if target_set is not None and len(target_set.targets) > 1 and not distribution_marker:
                return _ParsedQuotedOccurrence(
                    claim=None,
                    end=cursor + len(insertion_ending),
                    finding=_finding(
                        "kr.replay.target_group.distribution_marker_missing",
                        "a multi-target quoted insertion lacks the explicit 각각 distribution marker",
                        snippet=amendment_text[target_start : cursor + len(insertion_ending)],
                    ),
                )
            end = cursor + len(insertion_ending)
            if insertion_ending == "삽입한다" and end < len(amendment_text) and amendment_text[end] == ".":
                end += 1
            if len(insertions) > 1:
                return _ParsedQuotedOccurrence(
                    claim=KoreanQuotedInsertionGroupClaim(
                        target=target,
                        insertions=tuple(insertions),
                        clause_text=amendment_text[target_start:end],
                        source_span=(target_start, end),
                        target_set=target_set,
                    ),
                    end=end,
                    finding=_finding(
                        "kr.replay.quoted_insertion.group_typed",
                        "coordinated quoted insertions lowered to typed text-patch claims",
                        snippet=amendment_text[target_start:end],
                        blocking=False,
                    ),
                )
            return _ParsedQuotedOccurrence(
                claim=KoreanQuotedInsertionClaim(
                    target=target,
                    anchor_text=insertions[0].anchor_text,
                    insertion_text=insertions[0].insertion_text,
                    placement=insertions[0].placement,
                    clause_text=amendment_text[target_start:end],
                    source_span=(target_start, end),
                    target_set=target_set,
                ),
                end=end,
                finding=_finding(
                    "kr.replay.quoted_insertion.typed",
                    "quoted text insertion lowered to a typed text-patch claim",
                    snippet=amendment_text[target_start:end],
                    blocking=False,
                ),
            )
        if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
            break
        cursor = _skip_space(amendment_text, cursor + 1)
        if amendment_text.startswith("각각", cursor):
            if occurrence.target_set is None:
                # With one explicit target, ``각각`` owns the each-place
                # selector: every occurrence of this exact old span in that
                # target is replaced.  A target list uses the same surface
                # word for target distribution, which remains distinct.
                replace_all_occurrences = True
            else:
                distribution_marker = True
            cursor = _skip_space(amendment_text, cursor + len("각각"))
        deletion_ending = next(
            (
                candidate
                for candidate in ("삭제한다", "삭제하고", "삭제하며", "삭제하되")
                if amendment_text.startswith(candidate, cursor)
            ),
            None,
        )
        if deletion_ending is not None:
            if replacements:
                break
            target_set = occurrence.target_set
            if target_set is not None and len(target_set.targets) > 1 and not distribution_marker:
                return _ParsedQuotedOccurrence(
                    claim=None,
                    end=cursor + len(deletion_ending),
                    finding=_finding(
                        "kr.replay.target_group.distribution_marker_missing",
                        "a multi-target quoted deletion lacks the explicit 각각 distribution marker",
                        snippet=amendment_text[target_start : cursor + len(deletion_ending)],
                    ),
                )
            end = cursor + len(deletion_ending)
            if deletion_ending == "삭제한다" and end < len(amendment_text) and amendment_text[end] == ".":
                end += 1
            return _ParsedQuotedOccurrence(
                claim=KoreanQuotedDeletionClaim(
                    target=target,
                    deleted_text=old_text,
                    clause_text=amendment_text[target_start:end],
                    source_span=(target_start, end),
                    target_set=target_set,
                ),
                end=end,
                finding=_finding(
                    "kr.replay.quoted_deletion.typed",
                    "quoted text deletion lowered to a typed text-patch claim",
                    snippet=amendment_text[target_start:end],
                    blocking=False,
                ),
            )
        new = _scan_quote(amendment_text, cursor, closing_follow=("으로", "로"))
        if new is None:
            break
        new_text, cursor = new
        particle_end = _consume_particle(amendment_text, cursor)
        if particle_end is None:
            break
        replacements.append(KoreanQuotedReplacement(old_text=old_text, new_text=new_text))
        if insertions:
            continuation_replacements.append(replacements[-1])
        cursor = particle_end
        if cursor < len(amendment_text) and amendment_text[cursor] == ",":
            cursor += 1
            lookahead = _skip_space(amendment_text, cursor)
            if amendment_text.startswith(("제", "동조", "같은 조"), lookahead):
                end = cursor
                break
            cursor = lookahead
            continue
        if amendment_text.startswith("한다", cursor):
            end = cursor + len("한다")
            if end < len(amendment_text) and amendment_text[end] == ".":
                end += 1
            break
        renumber_continuation = _scan_quoted_renumber_continuation(
            amendment_text,
            cursor,
            target,
        )
        if renumber_continuation is not None:
            continuation_renumber, end = renumber_continuation
            break
        # Older Gazette drafting sometimes omits the comma between two
        # quoted replacements on the same target.  Admit only the exact
        # next-quote shape, and only for a single typed target; a target set
        # still requires its explicit distribution grammar.
        adjacent_cursor = _skip_space(amendment_text, cursor)
        if (
            occurrence.target_set is None
            and adjacent_cursor < len(amendment_text)
            and amendment_text[adjacent_cursor] in "\"“"
        ):
            adjacent_sequence = True
            cursor = adjacent_cursor
            continue
        connector = next(
            (
                separator
                for separator in ("하고", "하며", "하되")
                if amendment_text.startswith(separator, cursor)
            ),
            None,
        )
        if connector is not None:
            # ``로 하고, 제...`` / ``로 하며, 제...`` joins two
            # independently typed operative clauses.  The connector belongs
            # to the surrounding drafting syntax, not to either replacement
            # claim's semantic payload.  A narrow continuation production is
            # owned when the connector is followed by one quoted deletion on
            # the same target; a target-looking continuation remains outside
            # this claim so the batch parser can route it independently.
            continuation_cursor = _skip_space(amendment_text, cursor + len(connector))
            if continuation_cursor < len(amendment_text) and amendment_text[continuation_cursor] == ",":
                continuation_cursor = _skip_space(amendment_text, continuation_cursor + 1)
            if (
                occurrence.target_set is None
                and continuation_cursor < len(amendment_text)
                and amendment_text[continuation_cursor] in "\"“"
            ):
                deleted = _scan_quote(
                    amendment_text,
                    continuation_cursor,
                    closing_follow=("을", "를"),
                )
                if deleted is not None:
                    deleted_text, deletion_cursor = deleted
                    deletion_cursor = _skip_space(amendment_text, deletion_cursor)
                    if deletion_cursor < len(amendment_text) and amendment_text[deletion_cursor] in "을를":
                        deletion_cursor = _skip_space(amendment_text, deletion_cursor + 1)
                        if amendment_text.startswith("삭제한다", deletion_cursor):
                            end = deletion_cursor + len("삭제한다")
                            if end < len(amendment_text) and amendment_text[end] == ".":
                                end += 1
                            continuation_deletions.append(deleted_text)
                            break
            end = cursor
            break
        break
    if end is None or not replacements:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.quoted_replacement.clause_unparsed",
                "quoted replacement clause did not complete a typed replacement sequence",
                snippet=amendment_text[target_start : target_start + 400],
            ),
        )
    target_set = occurrence.target_set
    if insertions:
        if target_set is not None:
            return _ParsedQuotedOccurrence(
                claim=None,
                end=end,
                finding=_finding(
                    "kr.replay.quoted_insertion.mixed_target_group_unparsed",
                    "mixed quoted insertion/replacement continuation has an unsupported target group",
                    snippet=amendment_text[target_start:end],
                ),
            )
        if not continuation_replacements:
            return _ParsedQuotedOccurrence(
                claim=None,
                end=end,
                finding=_finding(
                    "kr.replay.quoted_insertion.mixed_continuation_missing",
                    "mixed quoted insertion continuation has no typed replacement tail",
                    snippet=amendment_text[target_start:end],
                ),
            )
        return _ParsedQuotedOccurrence(
            claim=KoreanQuotedInsertionGroupClaim(
                target=target,
                insertions=tuple(insertions),
                continuation_replacements=tuple(continuation_replacements),
                clause_text=amendment_text[target_start:end],
                source_span=(target_start, end),
                rule_id="kr.replay.quoted_insertion.mixed.v1",
            ),
            end=end,
            finding=_finding(
                "kr.replay.quoted_insertion.group_typed",
                "coordinated quoted insertions, including one typed replacement continuation, lowered to ordered text patches",
                snippet=amendment_text[target_start:end],
                blocking=False,
            ),
        )
    distribution_finding: KoreanReplayFinding | None = None
    if target_set is not None and not distribution_marker:
        if len(replacements) != 1:
            return _ParsedQuotedOccurrence(
                claim=None,
                end=end,
                finding=_finding(
                    "kr.replay.target_group.distribution_marker_missing",
                    "a multi-target quoted replacement lacks the explicit 각각 distribution marker",
                    snippet=amendment_text[target_start:end],
                ),
            )
        target_set = KoreanQuotedTargetSet(
            targets=target_set.targets,
            distribution=KoreanTargetDistribution.SINGLE_REPLACEMENT,
        )
        distribution_finding = _finding(
            "kr.replay.target_group.single_replacement_distribution",
            "one explicit quoted replacement is distributed across the complete target list",
            snippet=amendment_text[target_start:end],
            blocking=False,
        )
    rule_id = (
        "kr.replay.quoted_replacement.shorthand.v1"
        if occurrence.family == "quoted_replacement_shorthand"
        else "kr.replay.quoted_replacement.v1"
    )
    if adjacent_sequence:
        rule_id = "kr.replay.quoted_replacement.adjacent_sequence.v1"
    if continuation_deletions:
        rule_id = "kr.replay.quoted_replacement.continuation_deletion.v1"
    if continuation_renumber is not None:
        rule_id = continuation_renumber.rule_id
    if target_set is not None:
        target_set_rule = (
            "kr.replay.quoted_replacement.target_set.single_replacement.v1"
            if target_set.distribution is KoreanTargetDistribution.SINGLE_REPLACEMENT
            else "kr.replay.quoted_replacement.target_set.v1"
        )
        rule_id = (
            (
                "kr.replay.quoted_replacement.target_set.single_replacement.context_inferred.v1"
                if target_set.distribution is KoreanTargetDistribution.SINGLE_REPLACEMENT
                else "kr.replay.quoted_replacement.target_set.context_inferred.v1"
            )
            if occurrence.family == "quoted_replacement_target_group_shorthand"
            else target_set_rule
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanQuotedReplacementClaim(
            target=target,
            replacements=tuple(replacements),
            clause_text=amendment_text[target_start:end],
            source_span=(target_start, end),
            target_set=target_set,
            rule_id=rule_id,
            replace_all_occurrences=replace_all_occurrences,
            continuation_deletions=tuple(continuation_deletions),
            continuation_renumber=continuation_renumber,
        ),
        end=end,
        finding=(
            _finding(
                "kr.replay.quoted_replacement.continuation_deletion.v1",
                "same-target quoted deletion continuation lowered after the explicit replacement",
                snippet=amendment_text[target_start:end],
                blocking=False,
            )
            if continuation_deletions
            else _finding(
                "kr.replay.quoted_replacement.context_inferred",
                "quoted replacement target article is resolved from the explicit preceding article context",
                snippet=amendment_text[target_start:end],
                blocking=False,
            )
            if occurrence.family
            in {
                "quoted_replacement_shorthand",
                "quoted_replacement_target_group_shorthand",
            }
            and not adjacent_sequence
            else (
                _finding(
                    "kr.replay.quoted_replacement.renumber_typed.v1",
                    "same-parent quoted replacement carries an explicit child relabel migration",
                    snippet=amendment_text[target_start:end],
                    blocking=False,
                )
                if continuation_renumber is not None
                else (
                    _finding(
                        "kr.replay.quoted_replacement.adjacent_sequence.v1",
                        "adjacent quoted replacements without a comma were parsed as one ordered typed claim",
                        snippet=amendment_text[target_start:end],
                        blocking=False,
                    )
                    if adjacent_sequence
                    else distribution_finding
                )
            )
        ),
    )


def _parse_heading_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one complete article-title substitution occurrence."""

    article_reference = _scan_article_reference(amendment_text, occurrence.start)
    if article_reference is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.target_unparsed",
                "article-title substitution target is outside the canonical article grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target_text, cursor = article_reference
    cursor = _skip_space(amendment_text, cursor)
    if not amendment_text.startswith("의", cursor):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.facet_missing",
                "article-title substitution is missing the typed 제목 facet",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    cursor = _skip_space(amendment_text, cursor + len("의"))
    if not amendment_text.startswith("제목", cursor):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.facet_missing",
                "article-title substitution is missing the typed 제목 facet",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    cursor = _skip_space(amendment_text, cursor + len("제목"))
    if amendment_text.startswith("중", cursor):
        cursor = _skip_space(amendment_text, cursor + len("중"))
    old = _scan_quote(amendment_text, cursor, closing_follow=("을", "를"))
    if old is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.old_quote_missing",
                "article-title substitution has no typed old-title quote",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    old_text, cursor = old
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.old_particle_missing",
                "article-title substitution has no typed old-title particle",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    cursor = _skip_space(amendment_text, cursor + 1)
    new = _scan_quote(amendment_text, cursor, closing_follow=("으로", "로"))
    if new is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.new_quote_missing",
                "article-title substitution has no typed new-title quote",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    new_text, cursor = new
    particle_end = _consume_particle(amendment_text, cursor)
    if particle_end is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.new_particle_missing",
                "article-title substitution has no typed new-title particle",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    cursor = particle_end
    if amendment_text.startswith("한다", cursor):
        end = cursor + len("한다")
        if end < len(amendment_text) and amendment_text[end] == ".":
            end += 1
    elif amendment_text.startswith(("하고", "하며"), cursor):
        end = cursor
    else:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.operative_ending_missing",
                "article-title substitution has no typed operative ending",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if end != occurrence.end:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.span_mismatch",
                "article-title substitution scanner and parser disagree on clause span",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target = _parse_target(target_text)
    if target is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.heading_replacement.target_unparsed",
                "article-title substitution target is outside the canonical article grammar",
                snippet=target_text,
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanQuotedReplacementClaim(
            target=target,
            replacements=(KoreanQuotedReplacement(old_text=old_text, new_text=new_text),),
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id="kr.replay.heading_replacement.v1",
        ),
        end=occurrence.end,
    )


def _parse_article_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one complete flat whole-article replacement occurrence."""

    header = _article_operation_header(amendment_text, occurrence.start)
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.header_unparsed",
                "whole-article replacement header is outside the canonical article grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target_text, body_start, _header_end = header
    if target_text != occurrence.target_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.span_mismatch",
                "whole-article replacement scanner and parser disagree on target span",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target = _parse_target(target_text)
    if target is None or target.paragraph is not None or target.item is not None or target.subitem is not None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.target_unparsed",
                "whole-article replacement target is not a bare article reference",
                snippet=target_text,
            ),
        )
    replacement_text = amendment_text[body_start : occurrence.end].strip()
    if not replacement_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.body_missing",
                "whole-article replacement has no source article body",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    body_reference = _scan_article_reference(replacement_text, 0)
    if body_reference is None or body_reference[0] != target_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.body_opener_mismatch",
                "whole-article replacement body does not begin with the targeted article reference",
                snippet=replacement_text,
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanArticleReplacementClaim(
            target=target,
            replacement_text=replacement_text,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
        ),
        end=occurrence.end,
    )


def _parse_article_replacement_group_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one finite coordinated bare-article replacement list."""

    target_set = occurrence.target_set
    header = (
        _article_range_group_header(amendment_text, occurrence.start, insertion=False)
        if occurrence.family == "article_replacement_range"
        else _article_replacement_group_header(amendment_text, occurrence.start)
    )
    if target_set is None or len(target_set.targets) < 2:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.group_target_unparsed",
                "article replacement group did not produce at least two typed bare-article targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.group_header_unparsed",
                "article replacement group header is outside the canonical grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header.targets != target_set.targets:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.group_target_mismatch",
                "article replacement group scanner and parser disagree on targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if len(occurrence.payload_texts) != len(target_set.targets):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_replacement.group_body_unparsed",
                "article replacement group body does not contain one payload per target",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    is_range = target_set.distribution is KoreanTargetDistribution.RANGE_EACH
    return _ParsedQuotedOccurrence(
        claim=KoreanArticleReplacementGroupClaim(
            target=target_set.targets[0],
            target_set=target_set,
            replacement_texts=occurrence.payload_texts,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.article_replacement.range.v1"
                if is_range
                else "kr.replay.article_replacement.group.v1"
            ),
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.article_replacement.range_expanded"
            if is_range
            else "kr.replay.article_replacement.group_expanded",
            "bounded numeric whole-article replacement range expanded into typed article targets"
            if is_range
            else "finite coordinated whole-article replacement expanded into one typed operation per article",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_article_insertion_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one complete flat whole-article insertion occurrence."""

    header = _article_insertion_header(amendment_text, occurrence.start)
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.header_unparsed",
                "whole-article insertion header is outside the canonical grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target_text, body_start, _header_end = header
    target = _parse_target(target_text)
    if (
        target is None
        or target.paragraph is not None
        or target.item is not None
        or target.subitem is not None
    ):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.target_unparsed",
                "whole-article insertion target is not a bare article reference",
                snippet=target_text,
            ),
        )
    if target_text != occurrence.target_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.span_mismatch",
                "whole-article insertion scanner and parser disagree on target span",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    insertion_text = amendment_text[body_start : occurrence.end].strip()
    if not insertion_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.body_missing",
                "whole-article insertion has no source article body",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    body_reference = _scan_article_reference(insertion_text, 0)
    if body_reference is None or body_reference[0] != target_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.body_opener_mismatch",
                "whole-article insertion body does not begin with the targeted article reference",
                snippet=insertion_text,
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanArticleInsertionClaim(
            target=target,
            insertion_text=insertion_text,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
        ),
        end=occurrence.end,
    )


def _parse_article_insertion_group_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one finite coordinated bare-article insertion list."""

    target_set = occurrence.target_set
    header = (
        _article_range_group_header(amendment_text, occurrence.start, insertion=True)
        if occurrence.family == "article_insertion_range"
        else _article_insertion_group_header(amendment_text, occurrence.start)
    )
    if target_set is None or len(target_set.targets) < 2:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.group_target_unparsed",
                "article insertion group did not produce at least two typed bare-article targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.group_header_unparsed",
                "article insertion group header is outside the canonical grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header.targets != target_set.targets:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.group_target_mismatch",
                "article insertion group scanner and parser disagree on targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if len(occurrence.payload_texts) != len(target_set.targets):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_insertion.group_body_unparsed",
                "article insertion group body count does not match its typed targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    is_range = target_set.distribution is KoreanTargetDistribution.RANGE_EACH
    is_coordinated = target_set.distribution is KoreanTargetDistribution.COORDINATED_EACH
    return _ParsedQuotedOccurrence(
        claim=KoreanArticleInsertionGroupClaim(
            target=target_set.targets[0],
            target_set=target_set,
            insertion_texts=occurrence.payload_texts,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.article_insertion.range.v1"
                if is_range
                else "kr.replay.article_insertion.coordinated.v1"
                if is_coordinated
                else "kr.replay.article_insertion.group.v1"
            ),
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.article_insertion.range_expanded"
            if is_range
            else "kr.replay.article_insertion.coordinated_typed.v1"
            if is_coordinated
            else "kr.replay.article_insertion.group_expanded",
            "bounded numeric whole-article insertion range expanded into typed article targets"
            if is_range
            else "plural coordinated article insertion without 각각 was split into one typed payload per article"
            if is_coordinated
            else "finite coordinated bare-article insertion group expanded into typed payloads",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_article_repeal_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one exact bare whole-article repeal occurrence."""

    reference = _scan_article_reference(amendment_text, occurrence.start)
    if reference is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_repeal.target_unparsed",
                "whole-article repeal target is outside the canonical article grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target_text, cursor = reference
    target = _parse_target(target_text)
    if (
        target is None
        or target.paragraph is not None
        or target.item is not None
        or target.subitem is not None
    ):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_repeal.target_unparsed",
                "whole-article repeal target is not a bare article reference",
                snippet=target_text,
            ),
        )
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_repeal.particle_missing",
                "whole-article repeal is missing its typed object particle",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("삭제한다", cursor):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_repeal.ending_missing",
                "whole-article repeal is missing the typed 삭제한다 ending",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    end = cursor + len("삭제한다")
    if end < len(amendment_text) and amendment_text[end] == ".":
        end += 1
    if end != occurrence.end:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_repeal.span_mismatch",
                "whole-article repeal scanner and parser disagree on clause span",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanArticleRepealClaim(
            target=target,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
        ),
        end=occurrence.end,
    )


def _parse_article_repeal_group_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one finite coordinated bare-article repeal list."""

    target_set = occurrence.target_set
    if target_set is None or len(target_set.targets) < 2:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_repeal.group_target_unparsed",
                "coordinated article repeal did not produce at least two typed bare targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanArticleRepealClaim(
            target=target_set.targets[0],
            target_set=target_set,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id="kr.replay.article_repeal.group.v1",
        ),
        end=occurrence.end,
    )


def _parse_article_repeal_range_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one bounded numeric bare-article repeal range."""

    target_set = occurrence.target_set
    if (
        target_set is None
        or target_set.distribution is not KoreanTargetDistribution.RANGE_EACH
        or len(target_set.targets) < 2
    ):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.article_repeal.range_target_unparsed",
                "whole-article repeal range did not produce at least two typed bare targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanArticleRepealClaim(
            target=target_set.targets[0],
            target_set=target_set,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id="kr.replay.article_repeal.range.v1",
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.article_repeal.range_expanded",
            "bounded numeric whole-article range expanded into typed article targets",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_repeal_group_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one finite same-parent child repeal list."""

    target_set = occurrence.target_set
    if target_set is None or len(target_set.targets) < 2:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.group_target_unparsed",
                "coordinated scoped repeal did not produce at least two typed child targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedRepealClaim(
            target=target_set.targets[0],
            target_set=target_set,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.scoped_repeal.range.v1"
                if target_set.distribution is KoreanTargetDistribution.RANGE_EACH
                else "kr.replay.scoped_repeal.group.v1"
            ),
        ),
        end=occurrence.end,
        finding=(
            _finding(
                "kr.replay.scoped_repeal.range_expanded",
                "finite same-parent child range expanded into typed ordinal targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
                blocking=False,
            )
            if target_set.distribution is KoreanTargetDistribution.RANGE_EACH
            else None
        ),
    )


def _parse_scoped_repeal_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one exact single child-level repeal occurrence."""

    reference = _scan_target_reference(amendment_text, occurrence.start)
    if reference is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.target_unparsed",
                "scoped repeal target is outside the canonical article-child grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target_text, cursor = reference
    target = _parse_target(target_text)
    if target is None or (
        target.paragraph is None
        and target.item is None
        and target.subitem is None
    ):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.target_unparsed",
                "scoped repeal target must name a paragraph, item, or subitem",
                snippet=target_text,
            ),
        )
    cursor = _skip_space(amendment_text, cursor)
    if cursor >= len(amendment_text) or amendment_text[cursor] not in "을를":
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.particle_missing",
                "scoped repeal is missing its typed object particle",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    cursor = _skip_space(amendment_text, cursor + 1)
    if not amendment_text.startswith("삭제한다", cursor):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.ending_missing",
                "scoped repeal is missing the typed 삭제한다 ending",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    end = cursor + len("삭제한다")
    if end < len(amendment_text) and amendment_text[end] == ".":
        end += 1
    if end != occurrence.end:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.span_mismatch",
                "scoped repeal scanner and parser disagree on clause span",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedRepealClaim(
            target=target,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
        ),
        end=occurrence.end,
    )


def _parse_scoped_repeal_shorthand_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one context-resolved ``동조`` child repeal."""

    context = _scoped_insertion_context_article(amendment_text, occurrence.start)
    if context is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.context_unresolved",
                "동조 scoped repeal has no typed nearby article antecedent",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    _parent_text, parent = context
    cursor = _skip_space(amendment_text, occurrence.start + len("동조"))
    component = _scan_component_reference(amendment_text, cursor)
    if component is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.context_target_unparsed",
                "동조 scoped repeal child component is outside the canonical grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    component_text, _component_end = component
    target = _target_with_component(parent, component_text)
    if target is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.context_target_unparsed",
                "동조 scoped repeal child cannot be attached to its typed article antecedent",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedRepealClaim(
            target=target,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id="kr.replay.scoped_repeal.shorthand.v1",
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.scoped_repeal.context_inferred",
            "동조 scoped repeal target resolved from an explicit nearby article context",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_repeal_same_article_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one context-resolved ``같은 조`` child repeal."""

    context = _scoped_insertion_context_article(amendment_text, occurrence.start)
    target_set = occurrence.target_set
    if context is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_repeal.same_article_context_unresolved",
                "같은 조 scoped repeal has no typed nearby article antecedent",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    _parent_text, parent = context
    if target_set is None:
        cursor = _skip_space(amendment_text, occurrence.start + len("같은"))
        if not amendment_text.startswith("조", cursor):
            return _ParsedQuotedOccurrence(
                claim=None,
                end=occurrence.end,
                finding=_finding(
                    "kr.replay.scoped_repeal.same_article_target_unparsed",
                    "같은 조 scoped repeal is missing its article component boundary",
                    snippet=amendment_text[occurrence.start : occurrence.end],
                ),
            )
        cursor = _skip_space(amendment_text, cursor + len("조"))
        component = _scan_component_reference(amendment_text, cursor)
        if component is None:
            return _ParsedQuotedOccurrence(
                claim=None,
                end=occurrence.end,
                finding=_finding(
                    "kr.replay.scoped_repeal.same_article_target_unparsed",
                    "같은 조 scoped repeal child component is outside the canonical grammar",
                    snippet=amendment_text[occurrence.start : occurrence.end],
                ),
            )
        target = _target_with_component(parent, component[0])
        if target is None:
            return _ParsedQuotedOccurrence(
                claim=None,
                end=occurrence.end,
                finding=_finding(
                    "kr.replay.scoped_repeal.same_article_target_unparsed",
                    "같은 조 scoped repeal child cannot be attached to its typed article antecedent",
                    snippet=amendment_text[occurrence.start : occurrence.end],
                ),
            )
    else:
        target = target_set.targets[0]
    rule_id = (
        "kr.replay.scoped_repeal.same_article_range.v1"
        if target_set is not None
        and target_set.distribution is KoreanTargetDistribution.RANGE_EACH
        else "kr.replay.scoped_repeal.same_article.v1"
    )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedRepealClaim(
            target=target,
            target_set=target_set,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=rule_id,
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.scoped_repeal.context_inferred",
            "같은 조 scoped repeal target resolved from an explicit nearby article context",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_replacement_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one complete flat paragraph/item replacement occurrence."""

    header = _scoped_replacement_header(amendment_text, occurrence.start)
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.header_unparsed",
                "scoped replacement header is outside the canonical child grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    target_text, body_start, _header_end = header
    target = _parse_target(target_text)
    if target is None or (
        target.paragraph is None
        and target.item is None
        and target.subitem is None
    ):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.target_unparsed",
                "scoped replacement target must name a paragraph, item, or subitem",
                snippet=target_text,
            ),
        )
    replacement_text = amendment_text[body_start : occurrence.end].strip()
    if not replacement_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.body_missing",
                "scoped replacement has no source child body",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    opener_end = _child_body_opener_end(replacement_text, target)
    if opener_end is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.body_opener_mismatch",
                "scoped replacement body does not begin with the targeted child ordinal",
                snippet=replacement_text,
            ),
        )
    if (
        _has_nested_child_marker(replacement_text[opener_end:])
        and _structured_scoped_payload(replacement_text, target) is None
    ) or any(marker in replacement_text[opener_end:] for marker in ("[별표", "[별지")):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.structured_body_unparsed",
                "scoped replacement body carries nested child markers",
                snippet=replacement_text,
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedReplacementClaim(
            target=target,
            replacement_text=replacement_text,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
        ),
        end=occurrence.end,
    )


def _parse_scoped_replacement_all_children_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one typed paragraph ``각호`` replacement occurrence."""

    target_set = occurrence.target_set
    if (
        target_set is None
        or not target_set.targets
        or target_set.distribution is not KoreanTargetDistribution.ALL_CHILDREN
        or len(occurrence.payload_texts) != len(target_set.targets)
    ):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.all_children_body_unparsed",
                "paragraph 각호 replacement did not produce a complete typed item set",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedReplacementGroupClaim(
            target=target_set.targets[0],
            target_set=target_set,
            replacement_texts=occurrence.payload_texts,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id="kr.replay.scoped_replacement.all_children.v1",
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.scoped_replacement.all_children_expanded.v1",
            "paragraph 각호 replacement expanded sequential source items into typed child operations",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_replacement_group_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one finite same-parent child replacement group."""

    target_set = occurrence.target_set
    header = _scoped_replacement_group_header(amendment_text, occurrence.start)
    if target_set is None or len(target_set.targets) < 2:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.group_target_unparsed",
                "scoped replacement group did not produce at least two typed child targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.group_header_unparsed",
                "scoped replacement group header is outside the canonical child grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header.targets != target_set.targets:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.group_target_mismatch",
                "scoped replacement group scanner and parser disagree on targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if len(occurrence.payload_texts) != len(target_set.targets):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.group_body_unparsed",
                "scoped replacement group body count does not match its typed targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedReplacementGroupClaim(
            target=target_set.targets[0],
            target_set=target_set,
            replacement_texts=occurrence.payload_texts,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.scoped_replacement.group_shorthand.v1"
                if header.inferred_context
                else "kr.replay.scoped_replacement.group.v1"
            ),
        ),
        end=occurrence.end,
        finding=_finding(
            (
                "kr.replay.scoped_replacement.group_context_inferred"
                if header.inferred_context
                else "kr.replay.scoped_replacement.group_expanded"
            ),
            (
                "finite same-parent child replacement group expanded from a typed article context"
                if header.inferred_context
                else "finite same-parent child replacement group expanded into typed payloads"
            ),
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_replacement_range_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one bounded same-parent child replacement range."""

    target_set = occurrence.target_set
    if (
        target_set is None
        or target_set.distribution is not KoreanTargetDistribution.RANGE_EACH
        or len(target_set.targets) < 2
    ):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.range_target_unparsed",
                "scoped replacement range did not produce at least two typed child targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    header = _scoped_replacement_range_header(amendment_text, occurrence.start)
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_replacement.range_header_unparsed",
                "scoped replacement range header is outside the canonical grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedReplacementGroupClaim(
            target=target_set.targets[0],
            target_set=target_set,
            replacement_texts=occurrence.payload_texts,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.scoped_replacement.range_shorthand.v1"
                if header[3]
                else "kr.replay.scoped_replacement.range.v1"
            ),
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.scoped_replacement.range_expanded",
            "bounded same-parent child replacement range expanded into typed payloads",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_insertion_range_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one bounded same-parent child insertion range."""

    target_set = occurrence.target_set
    if target_set is None or len(target_set.targets) < 2:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.range_target_unparsed",
                "scoped insertion range did not produce at least two typed child targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if len(occurrence.payload_texts) != len(target_set.targets):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.range_body_unparsed",
                "scoped insertion range body count does not match its typed target range",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    header = _scoped_insertion_range_header(amendment_text, occurrence.start)
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.range_header_unparsed",
                "scoped insertion range header is outside the canonical child grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    _parent_text, _header_text, first_target, last_target, _body_start, _header_end, inferred = header
    expanded = _expand_scoped_numeric_range(first_target, last_target)
    if expanded != target_set.targets:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.range_span_mismatch",
                "scoped insertion range scanner and parser disagree on target span",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedInsertionGroupClaim(
            target=target_set.targets[0],
            target_set=target_set,
            insertion_texts=occurrence.payload_texts,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.scoped_insertion.range_shorthand.v1"
                if inferred
                else "kr.replay.scoped_insertion.range.v1"
            ),
        ),
        end=occurrence.end,
        finding=_finding(
            "kr.replay.scoped_insertion.range_expanded",
            "bounded same-parent child insertion range expanded into typed payloads",
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_insertion_group_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one finite same-parent child insertion list."""

    target_set = occurrence.target_set
    header = _scoped_insertion_group_header(amendment_text, occurrence.start)
    if target_set is None or len(target_set.targets) < 2:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.group_target_unparsed",
                "scoped insertion group did not produce at least two typed child targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.group_header_unparsed",
                "scoped insertion group header is outside the canonical child grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if header.targets != target_set.targets:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.group_target_mismatch",
                "scoped insertion group scanner and parser disagree on targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    if len(occurrence.payload_texts) != len(target_set.targets):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.group_body_unparsed",
                "scoped insertion group body count does not match its typed targets",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedInsertionGroupClaim(
            target=target_set.targets[0],
            target_set=target_set,
            insertion_texts=occurrence.payload_texts,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.scoped_insertion.group_shorthand.v1"
                if header.inferred_context
                else "kr.replay.scoped_insertion.group.v1"
            ),
        ),
        end=occurrence.end,
        finding=_finding(
            (
                "kr.replay.scoped_insertion.group_context_inferred"
                if header.inferred_context
                else "kr.replay.scoped_insertion.group_expanded"
            ),
            (
                "finite same-parent child insertion group expanded from a typed article context"
                if header.inferred_context
                else "finite same-parent child insertion group expanded into typed payloads"
            ),
            snippet=amendment_text[occurrence.start : occurrence.end],
            blocking=False,
        ),
    )


def _parse_scoped_insertion_occurrence(
    amendment_text: str,
    occurrence: _TargetOccurrence,
) -> _ParsedQuotedOccurrence:
    """Parse one complete flat paragraph/item insertion occurrence."""

    header_result = _scoped_insertion_header_any(amendment_text, occurrence.start)
    if header_result is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.header_unparsed",
                "scoped insertion header is outside the canonical child grammar",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    header, inferred_context = header_result
    _parent_text, child_text, target, body_start, _header_end = header
    if child_text != occurrence.target_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.span_mismatch",
                "scoped insertion scanner and parser disagree on child span",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    insertion_text = amendment_text[body_start : occurrence.end].strip()
    if not insertion_text:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.body_missing",
                "scoped insertion has no source child body",
                snippet=amendment_text[occurrence.start : occurrence.end],
            ),
        )
    opener_end = _child_body_opener_end(insertion_text, target)
    if opener_end is None:
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.body_opener_mismatch",
                "scoped insertion body does not begin with the inserted child ordinal",
                snippet=insertion_text,
            ),
        )
    if (
        _has_nested_child_marker(insertion_text[opener_end:])
        and _structured_scoped_payload(insertion_text, target) is None
    ) or any(marker in insertion_text[opener_end:] for marker in ("[별표", "[별지")):
        return _ParsedQuotedOccurrence(
            claim=None,
            end=occurrence.end,
            finding=_finding(
                "kr.replay.scoped_insertion.structured_body_unparsed",
                "scoped insertion body carries nested child markers",
                snippet=insertion_text,
            ),
        )
    return _ParsedQuotedOccurrence(
        claim=KoreanScopedInsertionClaim(
            target=target,
            insertion_text=insertion_text,
            clause_text=amendment_text[occurrence.start : occurrence.end],
            source_span=(occurrence.start, occurrence.end),
            rule_id=(
                "kr.replay.scoped_insertion.shorthand.v1"
                if inferred_context
                else "kr.replay.scoped_insertion.flat.v1"
            ),
        ),
        end=occurrence.end,
        finding=(
            _finding(
                "kr.replay.scoped_insertion.context_inferred",
                "scoped insertion target article is resolved from the explicit preceding article context",
                snippet=amendment_text[occurrence.start : occurrence.end],
                blocking=False,
            )
            if inferred_context
            else None
        ),
    )


def parse_korean_quoted_replacement(amendment_text: str) -> KoreanReplayParseResult:
    """Parse one grouped ``중 ... 로 한다`` replacement construction.

    This is intentionally a single scanner for the construction family.  It
    does not return a guessed operation when the clause shape is unsupported;
    it emits a bounded source residual instead.
    """

    if not amendment_text.strip():
        return KoreanReplayParseResult(
            claim=None,
            findings=(_finding("kr.replay.amendment_text_missing", "amendment text is empty"),),
        )
    if _target_group_occurrences(amendment_text):
        return KoreanReplayParseResult(
            claim=None,
            findings=(
                _finding(
                    "kr.replay.quoted_replacement.target_cardinality",
                    "quoted replacement has an explicit multi-target set; use the batch parser",
                    snippet=amendment_text,
                ),
            ),
        )
    matches = _target_occurrences(amendment_text)
    heading_matches = _heading_occurrences(amendment_text)
    article_replacement_group_matches = (
        *_article_replacement_group_occurrences(amendment_text),
        *_article_replacement_range_occurrences(amendment_text),
    )
    article_matches = _article_replacement_occurrences(amendment_text)
    article_insertion_group_matches = (
        *_article_insertion_group_occurrences(amendment_text),
        *_article_insertion_range_occurrences(amendment_text),
    )
    insertion_matches = _article_insertion_occurrences(amendment_text)
    repeal_group_matches = _article_repeal_group_occurrences(amendment_text)
    repeal_range_matches = _article_repeal_range_occurrences(amendment_text)
    repeal_matches = _article_repeal_occurrences(amendment_text)
    scoped_repeal_matches = _scoped_repeal_occurrences(amendment_text)
    scoped_repeal_shorthand_matches = _scoped_repeal_shorthand_occurrences(amendment_text)
    scoped_repeal_same_article_matches = _scoped_repeal_same_article_occurrences(amendment_text)
    scoped_replacement_group_matches = _scoped_replacement_group_occurrences(amendment_text)
    scoped_replacement_range_matches = _scoped_replacement_range_occurrences(amendment_text)
    scoped_replacement_all_children_matches = _scoped_replacement_all_children_occurrences(
        amendment_text
    )
    scoped_replacement_matches = _scoped_replacement_occurrences(amendment_text)
    scoped_insertion_group_matches = _scoped_insertion_group_occurrences(amendment_text)
    scoped_insertion_range_matches = _scoped_insertion_range_occurrences(amendment_text)
    scoped_insertion_matches = _scoped_insertion_occurrences(amendment_text)
    if sum(
        bool(group)
        for group in (
            matches,
            heading_matches,
            article_replacement_group_matches,
            article_matches,
            article_insertion_group_matches,
            insertion_matches,
            repeal_group_matches,
            repeal_range_matches,
            repeal_matches,
            scoped_repeal_matches,
            scoped_repeal_shorthand_matches,
            scoped_repeal_same_article_matches,
            scoped_replacement_group_matches,
            scoped_replacement_range_matches,
            scoped_replacement_all_children_matches,
            scoped_replacement_matches,
            scoped_insertion_group_matches,
            scoped_insertion_range_matches,
            scoped_insertion_matches,
        )
    ) > 1:
        return KoreanReplayParseResult(
            claim=None,
            findings=(
                _finding(
                    "kr.replay.quoted_replacement.target_cardinality",
                    "amendment mixes independently replayable target families; use the batch parser",
                    snippet=amendment_text,
                ),
            ),
        )
    if (
        len(matches) > 1
        or len(heading_matches) > 1
        or len(article_replacement_group_matches) > 1
        or len(article_matches) > 1
        or len(article_insertion_group_matches) > 1
        or len(insertion_matches) > 1
        or len(repeal_group_matches) > 1
        or len(repeal_range_matches) > 1
        or len(repeal_matches) > 1
        or len(scoped_repeal_matches) > 1
        or len(scoped_repeal_shorthand_matches) > 1
        or len(scoped_repeal_same_article_matches) > 1
        or len(scoped_replacement_group_matches) > 1
        or len(scoped_replacement_range_matches) > 1
        or len(scoped_replacement_all_children_matches) > 1
        or len(scoped_replacement_matches) > 1
        or len(scoped_insertion_group_matches) > 1
        or len(scoped_insertion_range_matches) > 1
        or len(scoped_insertion_matches) > 1
        or not matches
        and not heading_matches
        and not article_replacement_group_matches
        and not article_matches
        and not article_insertion_group_matches
        and not insertion_matches
        and not repeal_group_matches
        and not repeal_range_matches
        and not repeal_matches
        and not scoped_repeal_matches
        and not scoped_repeal_shorthand_matches
        and not scoped_repeal_same_article_matches
        and not scoped_replacement_group_matches
        and not scoped_replacement_range_matches
        and not scoped_replacement_all_children_matches
        and not scoped_replacement_matches
        and not scoped_insertion_group_matches
        and not scoped_insertion_range_matches
        and not scoped_insertion_matches
    ):
        return KoreanReplayParseResult(
            claim=None,
            findings=(
                _finding(
                    "kr.replay.quoted_replacement.target_cardinality",
                    (
                        "expected exactly one replayable target, found "
                        f"{len(matches) + len(heading_matches) + len(article_replacement_group_matches) + len(article_matches) + len(article_insertion_group_matches) + len(insertion_matches) + len(repeal_group_matches) + len(repeal_range_matches) + len(repeal_matches) + len(scoped_repeal_matches) + len(scoped_repeal_shorthand_matches) + len(scoped_repeal_same_article_matches) + len(scoped_replacement_group_matches) + len(scoped_replacement_range_matches) + len(scoped_replacement_all_children_matches) + len(scoped_replacement_matches) + len(scoped_insertion_group_matches) + len(scoped_insertion_range_matches) + len(scoped_insertion_matches)}"
                    ),
                    snippet=amendment_text,
                ),
            ),
        )
    occurrence = (
        matches[0]
        if matches
        else heading_matches[0]
        if heading_matches
        else article_replacement_group_matches[0]
        if article_replacement_group_matches
        else article_matches[0]
        if article_matches
        else article_insertion_group_matches[0]
        if article_insertion_group_matches
        else insertion_matches[0]
        if insertion_matches
        else repeal_group_matches[0]
        if repeal_group_matches
        else repeal_range_matches[0]
        if repeal_range_matches
        else repeal_matches[0]
        if repeal_matches
        else scoped_repeal_matches[0]
        if scoped_repeal_matches
        else scoped_repeal_shorthand_matches[0]
        if scoped_repeal_shorthand_matches
        else scoped_repeal_same_article_matches[0]
        if scoped_repeal_same_article_matches
        else scoped_replacement_group_matches[0]
        if scoped_replacement_group_matches
        else scoped_replacement_range_matches[0]
        if scoped_replacement_range_matches
        else scoped_replacement_all_children_matches[0]
        if scoped_replacement_all_children_matches
        else scoped_replacement_matches[0]
        if scoped_replacement_matches
        else scoped_insertion_group_matches[0]
        if scoped_insertion_group_matches
        else scoped_insertion_range_matches[0]
        if scoped_insertion_range_matches
        else scoped_insertion_matches[0]
    )
    parsed = (
        _parse_heading_occurrence(amendment_text, occurrence)
        if occurrence.family == "heading_replacement"
        else _parse_article_replacement_group_occurrence(amendment_text, occurrence)
        if occurrence.family in {"article_replacement_group", "article_replacement_range"}
        else _parse_article_occurrence(amendment_text, occurrence)
        if occurrence.family == "article_replacement"
        else _parse_article_insertion_group_occurrence(amendment_text, occurrence)
        if occurrence.family in {"article_insertion_group", "article_insertion_range"}
        else _parse_article_insertion_occurrence(amendment_text, occurrence)
        if occurrence.family == "article_insertion"
        else _parse_article_repeal_group_occurrence(amendment_text, occurrence)
        if occurrence.family == "article_repeal_group"
        else _parse_article_repeal_range_occurrence(amendment_text, occurrence)
        if occurrence.family == "article_repeal_range"
        else _parse_article_repeal_occurrence(amendment_text, occurrence)
        if occurrence.family == "article_repeal"
        else _parse_scoped_repeal_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_repeal"
        else _parse_scoped_repeal_shorthand_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_repeal_shorthand"
        else _parse_scoped_repeal_same_article_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_repeal_same_article"
        else _parse_scoped_replacement_group_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_replacement_group"
        else _parse_scoped_replacement_range_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_replacement_range"
        else _parse_scoped_replacement_all_children_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_replacement_all_children"
        else _parse_scoped_replacement_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_replacement"
        else _parse_scoped_insertion_group_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_insertion_group"
        else _parse_scoped_insertion_range_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_insertion_range"
        else _parse_scoped_insertion_occurrence(amendment_text, occurrence)
        if occurrence.family == "scoped_insertion"
        else _parse_quoted_occurrence(amendment_text, occurrence)
    )
    if parsed.claim is None:
        if parsed.finding is None:
            raise AssertionError("invariant violated: parsed.finding is not None")
        return KoreanReplayParseResult(claim=None, findings=(parsed.finding,))
    trailing = amendment_text[parsed.end :].lstrip()
    if trailing and not trailing.startswith("부칙"):
        if _is_editorial_omission_tail(trailing):
            return KoreanReplayParseResult(
                claim=parsed.claim,
                findings=(
                    _finding(
                        "kr.replay.quoted_replacement.editorial_omission_tail",
                        "typed clause is followed only by explicit editorial omission markers",
                        snippet=trailing,
                        blocking=False,
                    ),
                ),
            )
        return KoreanReplayParseResult(
            claim=None,
            findings=(
                _finding(
                    "kr.replay.quoted_replacement.trailing_operative_text",
                    "typed clause is followed by unsupported operative text",
                    snippet=trailing,
                ),
            ),
        )
    return KoreanReplayParseResult(
        claim=parsed.claim,
        findings=(parsed.finding,) if parsed.finding is not None else (),
    )


def parse_korean_quoted_replacement_batch(
    amendment_text: str,
) -> KoreanReplayBatchParseResult:
    """Parse every independently supported quoted clause in one amendment.

    Unlike the single-claim parser, this lane does not mistake a second
    operative clause for a parser crash.  Each structurally recognized clause
    becomes a typed claim; any target-like clause that cannot be owned remains
    a blocking batch residual.  The caller may use the claims for target-level
    replay diagnostics, but the residual prevents whole-act authorization.
    """

    if not amendment_text.strip():
        return KoreanReplayBatchParseResult(
            claims=(),
            findings=(_finding("kr.replay.amendment_text_missing", "amendment text is empty"),),
        )
    if _is_full_editorial_omission(amendment_text):
        return KoreanReplayBatchParseResult(
            claims=(),
            findings=(
                _finding(
                    "kr.replay.amendment_text.editorial_full_omission",
                    "source explicitly states that the amendment text is identical to the body and omitted",
                    snippet=amendment_text,
                    blocking=False,
                ),
            ),
        )
    group_matches = _target_group_occurrences(amendment_text)
    single_matches = _target_occurrences(amendment_text)
    quoted_shorthand_matches = (
        *_quoted_shorthand_occurrences(amendment_text),
        *_same_child_shorthand_occurrences(amendment_text),
    )
    heading_matches = _heading_occurrences(amendment_text)
    article_replacement_group_matches = (
        *_article_replacement_group_occurrences(amendment_text),
        *_article_replacement_range_occurrences(amendment_text),
    )
    article_matches = _article_replacement_occurrences(amendment_text)
    article_insertion_group_matches = (
        *_article_insertion_group_occurrences(amendment_text),
        *_article_insertion_range_occurrences(amendment_text),
    )
    insertion_matches = _article_insertion_occurrences(amendment_text)
    repeal_group_matches = _article_repeal_group_occurrences(amendment_text)
    repeal_range_matches = _article_repeal_range_occurrences(amendment_text)
    repeal_matches = _article_repeal_occurrences(amendment_text)
    scoped_repeal_group_matches = _scoped_repeal_group_occurrences(amendment_text)
    scoped_repeal_matches = _scoped_repeal_occurrences(amendment_text)
    scoped_repeal_shorthand_matches = _scoped_repeal_shorthand_occurrences(amendment_text)
    scoped_repeal_same_article_matches = _scoped_repeal_same_article_occurrences(amendment_text)
    scoped_replacement_group_matches = _scoped_replacement_group_occurrences(amendment_text)
    scoped_replacement_range_matches = _scoped_replacement_range_occurrences(amendment_text)
    scoped_replacement_all_children_matches = _scoped_replacement_all_children_occurrences(
        amendment_text
    )
    scoped_replacement_matches = _scoped_replacement_occurrences(amendment_text)
    scoped_insertion_group_matches = _scoped_insertion_group_occurrences(amendment_text)
    scoped_insertion_range_matches = _scoped_insertion_range_occurrences(amendment_text)
    scoped_insertion_matches = _scoped_insertion_occurrences(amendment_text)
    grouped_or_single = group_matches + tuple(
        occurrence
        for occurrence in single_matches
        if not any(
            grouped.start <= occurrence.start < grouped.end
            for grouped in group_matches
        )
    )
    ordered_matches = sorted(
        grouped_or_single
        + quoted_shorthand_matches
        + heading_matches
        + article_replacement_group_matches
        + article_matches
        + article_insertion_group_matches
        + insertion_matches
        + repeal_group_matches
        + repeal_range_matches
        + repeal_matches
        + scoped_repeal_group_matches
        + scoped_repeal_matches
        + scoped_repeal_shorthand_matches
        + scoped_repeal_same_article_matches
        + scoped_replacement_group_matches
        + scoped_replacement_range_matches
        + scoped_replacement_all_children_matches
        + scoped_replacement_matches
        + scoped_insertion_group_matches
        + scoped_insertion_range_matches
        + scoped_insertion_matches,
        key=lambda occurrence: (occurrence.start, -occurrence.end),
    )
    retained_matches: list[_TargetOccurrence] = []
    for occurrence in ordered_matches:
        if any(existing.start <= occurrence.start < existing.end for existing in retained_matches):
            continue
        retained_matches.append(occurrence)
    matches = tuple(retained_matches)
    target_like_count = sum(1 for _ in _OPERATIVE_TARGET_PREFILTER_RE.finditer(amendment_text))
    quoted_shorthand_prefilter_matches = tuple(
        _QUOTED_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
    )
    # A mixed explicit/``동조`` target group is owned by the target-group
    # recognizer above.  Do not count each inherited component a second time
    # as an orphan shorthand residual; the target-set claim carries the
    # complete source span and its context finding.
    grouped_shorthand_starts = {
        match.start()
        for match in quoted_shorthand_prefilter_matches
        if any(
            occurrence.target_set is not None
            and occurrence.start <= match.start() < occurrence.end
            for occurrence in group_matches
        )
    }
    quoted_shorthand_prefilter_count = len(quoted_shorthand_prefilter_matches) - len(
        grouped_shorthand_starts
    )
    same_child_shorthand_prefilter_count = sum(
        1 for _ in _SAME_CHILD_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
    )
    target_like_count += quoted_shorthand_prefilter_count
    target_like_count += same_child_shorthand_prefilter_count
    target_like_count += sum(1 for _ in _HEADING_TARGET_PREFILTER_RE.finditer(amendment_text))
    target_like_count += sum(
        1 for _ in _HEADING_VARIANT_TARGET_PREFILTER_RE.finditer(amendment_text)
    )
    raw_article_prefilter_count = sum(
        1 for _ in _ARTICLE_REPLACEMENT_PREFILTER_RE.finditer(amendment_text)
    )
    article_replacement_group_prefilter_count = sum(
        1 for _ in _ARTICLE_REPLACEMENT_GROUP_PREFILTER_RE.finditer(amendment_text)
    )
    article_replacement_range_prefilter_count = sum(
        1 for _ in _ARTICLE_REPLACEMENT_RANGE_PREFILTER_RE.finditer(amendment_text)
    )
    article_insertion_group_prefilter_count = sum(
        1 for _ in _ARTICLE_INSERTION_GROUP_PREFILTER_RE.finditer(amendment_text)
    )
    article_insertion_range_prefilter_count = sum(
        1 for _ in _ARTICLE_INSERTION_RANGE_PREFILTER_RE.finditer(amendment_text)
    )
    scoped_replacement_prefilter_count = sum(
        1 for _ in _SCOPED_REPLACEMENT_PREFILTER_RE.finditer(amendment_text)
    )
    scoped_replacement_all_children_prefilter_count = sum(
        1
        for _ in _SCOPED_REPLACEMENT_ALL_CHILDREN_PREFILTER_RE.finditer(amendment_text)
    )
    scoped_replacement_range_prefilter_count = sum(
        1 for _ in _SCOPED_REPLACEMENT_RANGE_PREFILTER_RE.finditer(amendment_text)
    )
    explicit_group_prefilter_matches = tuple(
        _SCOPED_REPLACEMENT_GROUP_PREFILTER_RE.finditer(amendment_text)
    )
    shorthand_group_prefilter_matches = tuple(
        _SCOPED_REPLACEMENT_GROUP_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
    )
    scoped_replacement_group_prefilter_count = len(shorthand_group_prefilter_matches) + sum(
        1
        for match in explicit_group_prefilter_matches
        if not any(
            shorthand.start() >= match.start() and shorthand.start() < match.end()
            for shorthand in shorthand_group_prefilter_matches
        )
    )
    # The broad article classifier intentionally covers the child form so the
    # source lane cannot hide it.  Once the child classifier owns that exact
    # production, do not report the same clause a second time as an article
    # residual or inflate target-like cardinality.
    article_prefilter_count = max(
        0,
        raw_article_prefilter_count
        - article_replacement_group_prefilter_count
        - article_replacement_range_prefilter_count
        - scoped_replacement_range_prefilter_count
        - scoped_replacement_prefilter_count
        - scoped_replacement_all_children_prefilter_count
        - scoped_replacement_group_prefilter_count,
    )
    target_like_count += article_prefilter_count
    target_like_count += (
        article_replacement_group_prefilter_count
        + article_replacement_range_prefilter_count
    )
    raw_insertion_prefilter_count = sum(
        1 for _ in _ARTICLE_INSERTION_PREFILTER_RE.finditer(amendment_text)
    )
    scoped_insertion_header_starts = set(_scoped_insertion_header_starts(amendment_text))
    scoped_insertion_range_starts = set(_scoped_insertion_range_header_starts(amendment_text))
    scoped_insertion_group_starts = set(_scoped_insertion_group_header_starts(amendment_text))
    # Count only exact typed headers.  The broad classifier is a routing
    # prefilter and may span a citation plus a later unrelated ``신설한다``;
    # treating that overlap as a second operation violates total accounting
    # by manufacturing a blocking residual for text already owned elsewhere.
    scoped_insertion_prefilter_count = len(
        scoped_insertion_header_starts
        - scoped_insertion_range_starts
        - scoped_insertion_group_starts
    )
    scoped_insertion_range_prefilter_count = len(scoped_insertion_range_starts)
    scoped_insertion_group_prefilter_count = len(scoped_insertion_group_starts)
    insertion_prefilter_count = max(
        0,
        raw_insertion_prefilter_count
        - article_insertion_group_prefilter_count
        - article_insertion_range_prefilter_count
        - scoped_insertion_prefilter_count
        - scoped_insertion_range_prefilter_count
        - scoped_insertion_group_prefilter_count,
    )
    target_like_count += insertion_prefilter_count
    target_like_count += (
        article_insertion_group_prefilter_count
        + article_insertion_range_prefilter_count
    )
    repeal_prefilter_count = sum(
        1 for _ in _ARTICLE_REPEAL_PREFILTER_RE.finditer(amendment_text)
    )
    repeal_prefilter_count += sum(
        1 for _ in _ARTICLE_REPEAL_VARIANT_PREFILTER_RE.finditer(amendment_text)
    )
    repeal_group_prefilter_count = sum(
        1 for _ in _ARTICLE_REPEAL_GROUP_PREFILTER_RE.finditer(amendment_text)
    )
    repeal_range_prefilter_count = sum(
        1 for _ in _ARTICLE_REPEAL_RANGE_PREFILTER_RE.finditer(amendment_text)
    )
    target_like_count += (
        repeal_prefilter_count
        + repeal_group_prefilter_count
        + repeal_range_prefilter_count
    )
    scoped_repeal_prefilter_count = sum(
        1 for _ in _SCOPED_REPEAL_PREFILTER_RE.finditer(amendment_text)
    )
    quoted_deletion_prefilter_count = sum(
        1 for _ in _QUOTED_DELETION_PREFILTER_RE.finditer(amendment_text)
    )
    scoped_repeal_shorthand_prefilter_count = sum(
        1 for _ in _SCOPED_REPEAL_SHORTHAND_PREFILTER_RE.finditer(amendment_text)
    )
    scoped_repeal_same_article_prefilter_count = len(
        _scoped_repeal_same_article_prefilter_starts(amendment_text)
    )
    # The broad explicit-child classifier also spans a ``동조`` shorthand
    # clause when an earlier article reference appears in the same sentence.
    # The shorthand family owns that production, so do not count it twice.
    scoped_repeal_prefilter_count = max(
        0,
        scoped_repeal_prefilter_count
        - quoted_deletion_prefilter_count
        - scoped_repeal_shorthand_prefilter_count
        - scoped_repeal_same_article_prefilter_count,
    )
    target_like_count += (
        scoped_repeal_prefilter_count
        + quoted_deletion_prefilter_count
        + scoped_repeal_shorthand_prefilter_count
        + scoped_repeal_same_article_prefilter_count
    )
    scoped_replacement_prefilter_count = max(
        0,
        scoped_replacement_prefilter_count
        - scoped_replacement_range_prefilter_count
        - scoped_replacement_group_prefilter_count,
    )
    target_like_count += scoped_replacement_prefilter_count
    target_like_count += scoped_replacement_group_prefilter_count
    target_like_count += scoped_replacement_range_prefilter_count
    target_like_count += scoped_replacement_all_children_prefilter_count
    target_like_count += scoped_insertion_prefilter_count
    target_like_count += scoped_insertion_range_prefilter_count
    target_like_count += scoped_insertion_group_prefilter_count
    claims: list[KoreanReplayClaim] = []
    findings: list[KoreanReplayFinding] = []
    parsed_spans: list[tuple[int, int]] = []
    failed_occurrences = 0
    for occurrence in matches:
        parsed = (
            _parse_heading_occurrence(amendment_text, occurrence)
            if occurrence.family == "heading_replacement"
            else _parse_article_replacement_group_occurrence(amendment_text, occurrence)
            if occurrence.family in {"article_replacement_group", "article_replacement_range"}
            else _parse_article_occurrence(amendment_text, occurrence)
            if occurrence.family == "article_replacement"
            else _parse_article_insertion_group_occurrence(amendment_text, occurrence)
            if occurrence.family in {"article_insertion_group", "article_insertion_range"}
            else _parse_article_insertion_occurrence(amendment_text, occurrence)
            if occurrence.family == "article_insertion"
            else _parse_article_repeal_group_occurrence(amendment_text, occurrence)
            if occurrence.family == "article_repeal_group"
            else _parse_article_repeal_range_occurrence(amendment_text, occurrence)
            if occurrence.family == "article_repeal_range"
            else _parse_article_repeal_occurrence(amendment_text, occurrence)
            if occurrence.family == "article_repeal"
            else _parse_scoped_repeal_group_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_repeal_group"
            else _parse_scoped_repeal_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_repeal"
            else _parse_scoped_repeal_shorthand_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_repeal_shorthand"
            else _parse_scoped_repeal_same_article_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_repeal_same_article"
            else _parse_scoped_replacement_group_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_replacement_group"
            else _parse_scoped_replacement_range_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_replacement_range"
            else _parse_scoped_replacement_all_children_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_replacement_all_children"
            else _parse_scoped_replacement_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_replacement"
            else _parse_scoped_insertion_group_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_insertion_group"
            else _parse_scoped_insertion_range_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_insertion_range"
            else _parse_scoped_insertion_occurrence(amendment_text, occurrence)
            if occurrence.family == "scoped_insertion"
            else _parse_quoted_occurrence(amendment_text, occurrence)
        )
        if parsed.claim is None:
            failed_occurrences += 1
            if parsed.finding is not None:
                findings.append(parsed.finding)
            continue
        claims.append(parsed.claim)
        parsed_spans.append(parsed.claim.source_span)
        if parsed.finding is not None:
            findings.append(parsed.finding)
    if article_prefilter_count > len(article_matches):
        findings.append(
            _finding(
                "kr.replay.article_replacement.structured_body_unparsed",
                "one or more whole-article replacement bodies are structured or otherwise outside the flat article grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text, _ARTICLE_REPLACEMENT_PREFILTER_RE, article_matches
                ),
            )
        )
    generic_shorthand_matches = tuple(
        occurrence
        for occurrence in quoted_shorthand_matches
        if amendment_text.startswith("동조", occurrence.start)
    )
    same_child_matches = tuple(
        occurrence
        for occurrence in quoted_shorthand_matches
        if amendment_text.startswith("동항", occurrence.start)
        or amendment_text.startswith("동호", occurrence.start)
        or amendment_text.startswith("동목", occurrence.start)
    )
    if quoted_shorthand_prefilter_count > len(generic_shorthand_matches):
        findings.append(
            _finding(
                "kr.replay.quoted_replacement.shorthand_unparsed",
                "one or more 동조 quoted replacement clauses lack a typed article antecedent",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _QUOTED_SHORTHAND_PREFILTER_RE,
                    generic_shorthand_matches,
                ),
            )
        )
    if same_child_shorthand_prefilter_count > len(same_child_matches):
        findings.append(
            _finding(
                "kr.replay.quoted_replacement.same_child_shorthand_unparsed",
                "one or more same-child quoted replacement clauses lack a typed antecedent",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SAME_CHILD_SHORTHAND_PREFILTER_RE,
                    same_child_matches,
                ),
            )
        )
    if article_replacement_group_prefilter_count > len(article_replacement_group_matches):
        findings.append(
            _finding(
                "kr.replay.article_replacement.group_unparsed",
                "one or more coordinated whole-article replacement groups remain outside the finite article grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _ARTICLE_REPLACEMENT_GROUP_PREFILTER_RE,
                    article_replacement_group_matches,
                ),
            )
        )
    if insertion_prefilter_count > len(insertion_matches):
        findings.append(
            _finding(
                "kr.replay.article_insertion.structured_body_unparsed",
                "one or more whole-article insertion bodies are structured or otherwise outside the flat article grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text, _ARTICLE_INSERTION_PREFILTER_RE, insertion_matches
                ),
            )
        )
    if article_insertion_group_prefilter_count > len(article_insertion_group_matches):
        findings.append(
            _finding(
                "kr.replay.article_insertion.group_unparsed",
                "one or more coordinated whole-article insertion groups remain outside the finite article grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _ARTICLE_INSERTION_GROUP_PREFILTER_RE,
                    article_insertion_group_matches,
                ),
            )
        )
    if repeal_group_prefilter_count > len(repeal_group_matches):
        findings.append(
            _finding(
                "kr.replay.article_repeal.group_unparsed",
                "one or more coordinated whole-article repeal lists remain outside the finite bare-article grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text, _ARTICLE_REPEAL_GROUP_PREFILTER_RE, repeal_group_matches
                ),
            )
        )
    if repeal_range_prefilter_count > len(repeal_range_matches):
        findings.append(
            _finding(
                "kr.replay.article_repeal.range_unparsed",
                "one or more whole-article repeal ranges remain outside the bounded numeric range grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text, _ARTICLE_REPEAL_RANGE_PREFILTER_RE, repeal_range_matches
                ),
            )
        )
    if repeal_prefilter_count > len(repeal_matches):
        findings.append(
            _finding(
                "kr.replay.article_repeal.unparsed",
                "one or more whole-article repeal clauses remain outside the bare-article grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text, _ARTICLE_REPEAL_PREFILTER_RE, repeal_matches
                ),
            )
        )
    if scoped_repeal_prefilter_count > len(scoped_repeal_group_matches) + len(scoped_repeal_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_repeal.unparsed",
                "one or more scoped repeal clauses remain outside the single-child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_REPEAL_PREFILTER_RE,
                    scoped_repeal_group_matches + scoped_repeal_matches,
                ),
            )
        )
    if scoped_repeal_shorthand_prefilter_count > len(scoped_repeal_shorthand_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_repeal.shorthand_unparsed",
                "one or more 동조 scoped repeal clauses remain outside the typed context grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_REPEAL_SHORTHAND_PREFILTER_RE,
                    scoped_repeal_shorthand_matches,
                ),
            )
        )
    if scoped_repeal_same_article_prefilter_count > len(scoped_repeal_same_article_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_repeal.same_article_unparsed",
                "one or more 같은 조 scoped repeal clauses remain outside the typed context grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_REPEAL_SAME_ARTICLE_ANCHOR_RE,
                    scoped_repeal_same_article_matches,
                ),
            )
        )
    if scoped_replacement_prefilter_count > len(scoped_replacement_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_replacement.unparsed",
                "one or more scoped replacement clauses remain outside the flat child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text, _SCOPED_REPLACEMENT_PREFILTER_RE, scoped_replacement_matches
                ),
            )
        )
    if scoped_replacement_group_prefilter_count > len(scoped_replacement_group_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_replacement.group_unparsed",
                "one or more scoped replacement groups remain outside the finite child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_REPLACEMENT_GROUP_PREFILTER_RE,
                    scoped_replacement_group_matches,
                ),
            )
        )
    if scoped_replacement_range_prefilter_count > len(scoped_replacement_range_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_replacement.range_unparsed",
                "one or more scoped replacement ranges remain outside the bounded child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_REPLACEMENT_RANGE_PREFILTER_RE,
                    scoped_replacement_range_matches,
                ),
            )
        )
    if scoped_replacement_all_children_prefilter_count > len(
        scoped_replacement_all_children_matches
    ):
        findings.append(
            _finding(
                "kr.replay.scoped_replacement.all_children_unparsed",
                "one or more paragraph 각호 replacements remain outside the sequential child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_REPLACEMENT_ALL_CHILDREN_PREFILTER_RE,
                    scoped_replacement_all_children_matches,
                ),
            )
        )
    if scoped_insertion_prefilter_count > len(scoped_insertion_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_insertion.unparsed",
                "one or more scoped insertion clauses remain outside the flat child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text, _SCOPED_INSERTION_PREFILTER_RE, scoped_insertion_matches
                ),
            )
        )
    if scoped_insertion_range_prefilter_count > len(scoped_insertion_range_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_insertion.range_unparsed",
                "one or more scoped insertion ranges remain outside the bounded child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_INSERTION_RANGE_PREFILTER_RE,
                    scoped_insertion_range_matches,
                ),
            )
        )
    if scoped_insertion_group_prefilter_count > len(scoped_insertion_group_matches):
        findings.append(
            _finding(
                "kr.replay.scoped_insertion.group_unparsed",
                "one or more scoped insertion groups remain outside the finite child grammar",
                snippet=_residual_prefilter_snippet(
                    amendment_text,
                    _SCOPED_INSERTION_GROUP_PREFILTER_RE,
                    scoped_insertion_group_matches,
                ),
            )
        )
    if not claims:
        if not findings:
            findings.append(
                _finding(
                    "kr.replay.quoted_replacement.target_cardinality",
                    "no independently replayable quoted-replacement clause was found",
                    snippet=amendment_text,
                )
            )
        return KoreanReplayBatchParseResult(claims=(), findings=tuple(findings))
    if failed_occurrences or target_like_count > len(matches):
        findings.append(
            _finding(
                "kr.replay.batch.partial_coverage",
                (
                    f"{max(failed_occurrences, target_like_count - len(matches))} target-like "
                    "quoted clauses remain outside the canonical parser"
                ),
                snippet=amendment_text,
            )
        )
    covered_end = max(end for _, end in parsed_spans)
    trailing = amendment_text[covered_end:].lstrip()
    if trailing and not trailing.startswith("부칙"):
        if _is_editorial_omission_tail(trailing):
            findings.append(
                _finding(
                    "kr.replay.batch.editorial_omission_tail",
                    "supported quoted clauses are followed only by explicit editorial omission markers",
                    snippet=trailing,
                    blocking=False,
                )
            )
        else:
            findings.append(
                _finding(
                    "kr.replay.batch.trailing_operative_residual",
                    "supported quoted clauses are followed by unowned operative text",
                    snippet=trailing,
                )
            )
    return KoreanReplayBatchParseResult(claims=tuple(claims), findings=tuple(findings))


def _canonical_label(label: str) -> str:
    circled = {
        "①": "1", "②": "2", "③": "3", "④": "4", "⑤": "5",
        "⑥": "6", "⑦": "7", "⑧": "8", "⑨": "9", "⑩": "10",
        "⑪": "11", "⑫": "12", "⑬": "13", "⑭": "14", "⑮": "15",
        "⑯": "16", "⑰": "17", "⑱": "18", "⑲": "19", "⑳": "20",
    }
    value = label.strip().rstrip(".")
    return circled.get(value, value)
