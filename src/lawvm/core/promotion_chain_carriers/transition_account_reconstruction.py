"""Private RC0 transition-account reconstruction comparison.

This scaffold owns one seam only: total, fail-closed comparison of an already
decoded proposed :class:`_TransitionAccountRC0` with a separately constructed
account of that exact same private type.  It does not decode primitive
manifests, execute a transition, know any frontend or jurisdiction, consume
preflight/validation results, authorize mutation, or serialize validation or
reconstruction provenance.  ``VERIFIED`` therefore means only exact equality
under the named RC0 comparison profile.

Bank trigger: focused hostile tests demonstrate exact-type rejection, explicit
missing/unsupported outcomes, mismatch rejection, and equality of distinct
account instances.  Stop trigger: this module would need to parse manifests,
retain producer decision surfaces, execute/replay, infer jurisdiction-local
semantics, mint authority, or grow a generic reconstruction ontology.
Parity/replacement trigger: a real verifier independently constructs the
neutral account from canonical primitive inputs and reaches parity on the
declared qualification matrix.  Deletion trigger: a heterogeneous,
owner-ratified neutral account/verifier grammar replaces RC0 with an explicit
identity crosswalk and semantic-equivalence gate; no public v1 identity is
reserved here.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from .hashing import is_content_hash
from .transition_account import _TransitionAccountRC0

TRANSITION_ACCOUNT_RECONSTRUCTION_COMPARISON_RULE_ID_RC0 = (
    "lawvm.transition_account_reconstruction.exact_value_equality.rc0"
)
TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0 = (
    "lawvm.transition_account_reconstruction.decoded_value_pair.rc0"
)

_MAX_PROFILE_ID_LENGTH = 200


class TransitionAccountReconstructionStatusRC0(StrEnum):
    """Closed result statuses for the private RC0 comparison seam."""

    VERIFIED = "VERIFIED"
    REJECTED = "REJECTED"
    UNSUPPORTED = "UNSUPPORTED"
    UNCHECKABLE = "UNCHECKABLE"


class TransitionAccountReconstructionIssueCodeRC0(StrEnum):
    """Exact issue vocabulary for non-verified RC0 results."""

    ACCOUNT_MISMATCH = "ACCOUNT_MISMATCH"
    PROPOSED_ACCOUNT_MISSING = "PROPOSED_ACCOUNT_MISSING"
    RECONSTRUCTED_ACCOUNT_MISSING = "RECONSTRUCTED_ACCOUNT_MISSING"
    RECONSTRUCTED_ACCOUNT_NOT_DISTINCT = "RECONSTRUCTED_ACCOUNT_NOT_DISTINCT"
    RECONSTRUCTION_PROFILE_UNSUPPORTED = "RECONSTRUCTION_PROFILE_UNSUPPORTED"


_ISSUE_PATH_BY_CODE = {
    TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH: "transition_account",
    TransitionAccountReconstructionIssueCodeRC0.PROPOSED_ACCOUNT_MISSING: "proposed_account",
    TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_MISSING: (
        "reconstructed_account"
    ),
    TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_NOT_DISTINCT: (
        "reconstructed_account"
    ),
    TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTION_PROFILE_UNSUPPORTED: (
        "reconstruction_profile_id"
    ),
}


def _validate_profile_id(value: str, field_name: str) -> None:
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str")
    if (
        not value
        or value != value.strip()
        or len(value) > _MAX_PROFILE_ID_LENGTH
    ):
        raise ValueError(
            f"{field_name} must be a non-empty bounded canonical string"
        )


def _validate_optional_account_root(value: str | None, field_name: str) -> None:
    if value is None:
        return
    if type(value) is not str:
        raise TypeError(f"{field_name} must be exactly str or None")
    if not is_content_hash(value):
        raise ValueError(f"{field_name} must be a canonical content hash")


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionAccountReconstructionIssueRC0:
    """One exact, path-bearing reason a comparison was not verified."""

    code: TransitionAccountReconstructionIssueCodeRC0
    requested_profile_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.code) is not TransitionAccountReconstructionIssueCodeRC0:
            raise TypeError(
                "reconstruction issue code must be the exact RC0 enum"
            )
        if (
            self.code
            is TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTION_PROFILE_UNSUPPORTED
        ):
            if self.requested_profile_id is None:
                raise ValueError(
                    "unsupported-profile issue requires requested_profile_id"
                )
            _validate_profile_id(
                self.requested_profile_id,
                "requested_profile_id",
            )
            if (
                self.requested_profile_id
                == TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
            ):
                raise ValueError(
                    "unsupported-profile issue cannot name the supported RC0 profile"
                )
        elif self.requested_profile_id is not None:
            raise ValueError(
                "only unsupported-profile issues may carry requested_profile_id"
            )

    @property
    def carrier_path(self) -> str:
        """Return the fixed path owned by this exact issue code."""

        return _ISSUE_PATH_BY_CODE[self.code]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class TransitionAccountReconstructionResultRC0:
    """Process-local RC0 comparison result; never an authority carrier."""

    reconstruction_status: TransitionAccountReconstructionStatusRC0
    proposed_account_root: str | None
    reconstructed_account_root: str | None
    issues: tuple[TransitionAccountReconstructionIssueRC0, ...]
    comparison_rule_id: str = (
        TRANSITION_ACCOUNT_RECONSTRUCTION_COMPARISON_RULE_ID_RC0
    )
    reconstruction_profile_id: str = (
        TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
    )

    authorizes_mutation: ClassVar[bool] = False
    proves_validation: ClassVar[bool] = False
    proves_independent_reconstruction: ClassVar[bool] = False

    def __post_init__(self) -> None:
        if (
            type(self.reconstruction_status)
            is not TransitionAccountReconstructionStatusRC0
        ):
            raise TypeError(
                "reconstruction_status must be the exact RC0 enum"
            )
        if type(self.comparison_rule_id) is not str:
            raise TypeError("comparison_rule_id must be exactly str")
        if (
            self.comparison_rule_id
            != TRANSITION_ACCOUNT_RECONSTRUCTION_COMPARISON_RULE_ID_RC0
        ):
            raise ValueError("comparison result names the wrong RC0 rule")
        if type(self.reconstruction_profile_id) is not str:
            raise TypeError("reconstruction_profile_id must be exactly str")
        if (
            self.reconstruction_profile_id
            != TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
        ):
            raise ValueError("comparison result names the wrong RC0 profile")
        _validate_optional_account_root(
            self.proposed_account_root,
            "proposed_account_root",
        )
        _validate_optional_account_root(
            self.reconstructed_account_root,
            "reconstructed_account_root",
        )
        if type(self.issues) is not tuple or any(
            type(issue) is not TransitionAccountReconstructionIssueRC0
            for issue in self.issues
        ):
            raise TypeError(
                "reconstruction issues must be an exact tuple of RC0 issues"
            )
        codes = tuple(issue.code for issue in self.issues)
        if len(set(codes)) != len(codes):
            raise ValueError("reconstruction issues must not duplicate codes")

        if (
            self.reconstruction_status
            is TransitionAccountReconstructionStatusRC0.VERIFIED
        ):
            if (
                self.proposed_account_root is None
                or self.reconstructed_account_root is None
                or self.proposed_account_root != self.reconstructed_account_root
                or self.issues
            ):
                raise ValueError(
                    "VERIFIED requires equal present roots and zero issues"
                )
            return

        if (
            self.reconstruction_status
            is TransitionAccountReconstructionStatusRC0.REJECTED
        ):
            if (
                self.proposed_account_root is None
                or self.reconstructed_account_root is None
                or self.proposed_account_root == self.reconstructed_account_root
                or codes
                != (
                    TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH,
                )
            ):
                raise ValueError(
                    "REJECTED requires unequal present roots and ACCOUNT_MISMATCH"
                )
            return

        if (
            self.reconstruction_status
            is TransitionAccountReconstructionStatusRC0.UNSUPPORTED
        ):
            if (
                self.proposed_account_root is not None
                or self.reconstructed_account_root is not None
                or codes
                != (
                    TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTION_PROFILE_UNSUPPORTED,
                )
            ):
                raise ValueError(
                    "UNSUPPORTED requires only a profile issue and no account roots"
                )
            return

        if (
            codes
            == (
                TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_NOT_DISTINCT,
            )
            and self.proposed_account_root is not None
            and self.proposed_account_root == self.reconstructed_account_root
        ):
            return
        expected_missing_codes: list[
            TransitionAccountReconstructionIssueCodeRC0
        ] = []
        if self.proposed_account_root is None:
            expected_missing_codes.append(
                TransitionAccountReconstructionIssueCodeRC0.PROPOSED_ACCOUNT_MISSING
            )
        if self.reconstructed_account_root is None:
            expected_missing_codes.append(
                TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_MISSING
            )
        if not expected_missing_codes or codes != tuple(expected_missing_codes):
            raise ValueError(
                "UNCHECKABLE requires exact missing-account issues or a "
                "non-distinct reconstruction issue"
            )

    @classmethod
    def unsupported_profile(
        cls,
        requested_profile_id: str,
    ) -> TransitionAccountReconstructionResultRC0:
        """Construct the explicit unsupported-profile result path."""

        if cls is not TransitionAccountReconstructionResultRC0:
            raise TypeError(
                "unsupported_profile requires the exact RC0 result type"
            )
        issue = TransitionAccountReconstructionIssueRC0(
            code=TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTION_PROFILE_UNSUPPORTED,
            requested_profile_id=requested_profile_id,
        )
        return cls(
            reconstruction_status=(
                TransitionAccountReconstructionStatusRC0.UNSUPPORTED
            ),
            proposed_account_root=None,
            reconstructed_account_root=None,
            issues=(issue,),
        )

    @classmethod
    def uncheckable_missing(
        cls,
        *,
        proposed_account: _TransitionAccountRC0 | None,
        reconstructed_account: _TransitionAccountRC0 | None,
    ) -> TransitionAccountReconstructionResultRC0:
        """Construct the explicit path for one or two absent account values."""

        if cls is not TransitionAccountReconstructionResultRC0:
            raise TypeError(
                "uncheckable_missing requires the exact RC0 result type"
            )
        proposed_root = _validated_account_root(
            proposed_account,
            "proposed_account",
        )
        reconstructed_root = _validated_account_root(
            reconstructed_account,
            "reconstructed_account",
        )
        issues: list[TransitionAccountReconstructionIssueRC0] = []
        if proposed_account is None:
            issues.append(
                TransitionAccountReconstructionIssueRC0(
                    code=TransitionAccountReconstructionIssueCodeRC0.PROPOSED_ACCOUNT_MISSING
                )
            )
        if reconstructed_account is None:
            issues.append(
                TransitionAccountReconstructionIssueRC0(
                    code=TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_MISSING
                )
            )
        if not issues:
            raise ValueError(
                "uncheckable_missing requires at least one absent account"
            )
        return cls(
            reconstruction_status=(
                TransitionAccountReconstructionStatusRC0.UNCHECKABLE
            ),
            proposed_account_root=proposed_root,
            reconstructed_account_root=reconstructed_root,
            issues=tuple(issues),
        )


def _validated_account_root(
    account: _TransitionAccountRC0 | None,
    field_name: str,
) -> str | None:
    if account is None:
        return None
    if type(account) is not _TransitionAccountRC0:
        raise TypeError(f"{field_name} must be exactly _TransitionAccountRC0 or None")
    recomputed_root = account.recompute_root()
    if account.transition_account_root != recomputed_root:
        raise ValueError(f"{field_name} carries a stale transition-account root")
    return recomputed_root


def compare_transition_account_reconstruction_rc0(
    *,
    proposed_account: _TransitionAccountRC0 | None,
    reconstructed_account: _TransitionAccountRC0 | None,
    reconstruction_profile_id: str = (
        TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
    ),
) -> TransitionAccountReconstructionResultRC0:
    """Compare exact RC0 values after all availability/profile checks.

    The proposed value is expected to come from
    :meth:`_TransitionAccountRC0.from_canonical_bytes`; construction and
    decoding remain outside this module.  Distinct object identity is only a
    necessary process-local guard against passing the same value twice, not
    proof of independent implementation or provenance.  Exact account equality
    is deliberately the final semantic decision.
    """

    _validate_profile_id(
        reconstruction_profile_id,
        "reconstruction_profile_id",
    )
    if (
        reconstruction_profile_id
        != TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0
    ):
        return TransitionAccountReconstructionResultRC0.unsupported_profile(
            reconstruction_profile_id
        )

    proposed_root = _validated_account_root(
        proposed_account,
        "proposed_account",
    )
    reconstructed_root = _validated_account_root(
        reconstructed_account,
        "reconstructed_account",
    )
    if proposed_account is None or reconstructed_account is None:
        return TransitionAccountReconstructionResultRC0.uncheckable_missing(
            proposed_account=proposed_account,
            reconstructed_account=reconstructed_account,
        )
    if proposed_account is reconstructed_account:
        return TransitionAccountReconstructionResultRC0(
            reconstruction_status=(
                TransitionAccountReconstructionStatusRC0.UNCHECKABLE
            ),
            proposed_account_root=proposed_root,
            reconstructed_account_root=reconstructed_root,
            issues=(
                TransitionAccountReconstructionIssueRC0(
                    code=TransitionAccountReconstructionIssueCodeRC0.RECONSTRUCTED_ACCOUNT_NOT_DISTINCT
                ),
            ),
        )

    if proposed_account == reconstructed_account:
        return TransitionAccountReconstructionResultRC0(
            reconstruction_status=(
                TransitionAccountReconstructionStatusRC0.VERIFIED
            ),
            proposed_account_root=proposed_root,
            reconstructed_account_root=reconstructed_root,
            issues=(),
        )
    return TransitionAccountReconstructionResultRC0(
        reconstruction_status=(
            TransitionAccountReconstructionStatusRC0.REJECTED
        ),
        proposed_account_root=proposed_root,
        reconstructed_account_root=reconstructed_root,
        issues=(
            TransitionAccountReconstructionIssueRC0(
                code=TransitionAccountReconstructionIssueCodeRC0.ACCOUNT_MISMATCH
            ),
        ),
    )


__all__ = [
    "TRANSITION_ACCOUNT_RECONSTRUCTION_COMPARISON_RULE_ID_RC0",
    "TRANSITION_ACCOUNT_RECONSTRUCTION_PROFILE_ID_RC0",
    "TransitionAccountReconstructionIssueCodeRC0",
    "TransitionAccountReconstructionIssueRC0",
    "TransitionAccountReconstructionResultRC0",
    "TransitionAccountReconstructionStatusRC0",
    "compare_transition_account_reconstruction_rc0",
]
