"""Typed cited-version evidence carried across uncovered-body recovery.

The ordinary selector pass binds a cited-version dependency directly to a
canonical ``LegalOperation``.  A section candidate that is deliberately
withheld at that seam may still be recovered from the typed source-body
coverage lane.  This module carries only the validated, unique section-level
selector evidence needed to rebind that recovered operation; it is not a
surface parser and it is not replay authority on its own.
"""
from __future__ import annotations

from dataclasses import dataclass

from lawvm.core.ir import LegalAddress, TargetVersionDependency
from lawvm.finland.helpers import _norm_num_token


FI_TARGET_VERSION_RECOVERY_REBIND_RULE_ID = (
    "fi.target_version_selector.recovery_rebind.v1"
)
FI_TARGET_VERSION_RECOVERY_DEFER_RULE_ID = (
    "fi.target_version_selector.recovery_defer.v1"
)


@dataclass(frozen=True, slots=True)
class TargetVersionRecoveryBinding:
    """One parser-validated, exact section selector for recovery rebinding."""

    target_label: str
    cited_statute_id: str
    rule_id: str
    source_span: tuple[int, int]

    def __post_init__(self) -> None:
        normalized_label = _norm_num_token(self.target_label)
        if not normalized_label or normalized_label != self.target_label:
            raise ValueError(
                "TargetVersionRecoveryBinding.target_label must be canonical"
            )
        if (
            type(self.cited_statute_id) is not str
            or not self.cited_statute_id.strip()
            or self.cited_statute_id != self.cited_statute_id.strip()
        ):
            raise ValueError(
                "TargetVersionRecoveryBinding.cited_statute_id must be exact"
            )
        if (
            type(self.rule_id) is not str
            or not self.rule_id.strip()
            or self.rule_id != self.rule_id.strip()
        ):
            raise ValueError("TargetVersionRecoveryBinding.rule_id must be exact")
        if (
            type(self.source_span) is not tuple
            or len(self.source_span) != 2
            or any(type(index) is not int for index in self.source_span)
            or self.source_span[0] < 0
            or self.source_span[1] <= self.source_span[0]
        ):
            raise ValueError(
                "TargetVersionRecoveryBinding.source_span must be a valid span"
            )

    def dependency_for(self, target: LegalAddress) -> TargetVersionDependency:
        """Bind this source selector to one recovered body-section address."""

        if (
            not target.path
            or target.path[-1] != ("section", self.target_label)
            or target.special is not None
            or target.ordinals
            or target.root is not None
        ):
            raise ValueError(
                "target-version recovery binding requires an exact body section"
            )
        return TargetVersionDependency(
            source_statute_id=self.cited_statute_id,
            target=target,
            rule_id=self.rule_id,
            source_span=self.source_span,
        )


@dataclass(frozen=True, slots=True)
class TargetVersionRecoveryBindingSet:
    """Validated recovery selectors plus labels rejected at the source waist."""

    bindings: tuple[TargetVersionRecoveryBinding, ...] = ()
    rejected_target_labels: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        by_label: dict[str, TargetVersionRecoveryBinding] = {}
        for binding in self.bindings:
            if type(binding) is not TargetVersionRecoveryBinding:
                raise TypeError(
                    "TargetVersionRecoveryBindingSet.bindings must contain "
                    "TargetVersionRecoveryBinding values"
                )
            prior = by_label.get(binding.target_label)
            if prior is not None:
                raise ValueError(
                    "recovery selector set cannot carry duplicate or competing "
                    "bindings for "
                    f"section {binding.target_label!r}"
                )
            by_label[binding.target_label] = binding
        normalized_rejected = frozenset(
            _norm_num_token(label)
            for label in self.rejected_target_labels
            if _norm_num_token(label)
        )
        object.__setattr__(self, "rejected_target_labels", normalized_rejected)

    def for_target(self, target_label: str) -> TargetVersionRecoveryBinding | None:
        """Return one admitted selector, never a guessed competing candidate."""

        normalized = _norm_num_token(target_label)
        if not normalized or normalized in self.rejected_target_labels:
            return None
        matches = tuple(
            binding for binding in self.bindings if binding.target_label == normalized
        )
        if len(matches) != 1:
            return None
        return matches[0]
