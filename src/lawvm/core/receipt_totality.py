"""Receipt-totality contract for the universal apply seam (B-enforcement inc 5).

Design reference: ``notes/APPLY_RESOLUTION_AND_RECEIPT_CONTRACT.md`` §4–§5.
FI reference: ``finland/apply_resolved_op._collect_op_write_receipt`` (the per-op
``WriteReceipt`` producer the seam's ``emit_receipts`` generalizes).

WHAT THIS IS. The seam already SYNTHESIZES the per-op
:class:`~lawvm.core.write_receipt.WriteReceipt` (``apply_seam._synthesize_receipt``,
gated on ``profile.emit_receipts``). What was MISSING is the TOTALITY CONTRACT —
the receipt analogue of coverage-totality
(``core/coverage_totality.assert_coverage_totality``):

    every landed write ⇒ exactly one receipt;
    no landed write without a receipt;
    no receipt without a landed write.

i.e. *landed-writes ↔ receipts is a bijection*. This module is the pure,
dependency-light contract over an accumulated per-op ledger. The canonical
apply seam uses ``mode="block"`` by default: a violation emits
``APPLY.RECEIPT_TOTALITY_REQUIRED`` and rejects the provisional write before it
can leave the seam. ``mode="observe"`` remains an explicit migration/audit lane
that emits ``APPLY.RECEIPT_TOTALITY_OBSERVED`` without granting authority.

WHY A LEDGER, NOT A PER-OP CHECK. A receipt is the OUTPUT of one ``apply_op``
call, but TOTALITY is a multi-op property: the bijection between the set of
landed writes and the set of receipts emitted across an apply run. So the
contract is a pure function over an accumulated ledger of per-op outcomes
(:class:`ReceiptLedgerEntry`), exactly as ``assert_coverage_totality`` runs over
the accumulated ``CoverageClaim`` ledger. The seam accumulates one entry per
``apply_op`` call (landed flag + the synthesized receipt) and runs this contract
over the running ledger; the per-op slice of the contract (a landed write under
``emit_receipts`` that produced no receipt, or a receipt with no landed write)
is the witness the seam emits.

THE EMIT-RECEIPTS GATE. A profile with ``emit_receipts=False`` (the cheaper fold)
INTENTIONALLY lands writes with no receipt — that is not a totality violation, it
is the profile declaring it produces no receipts. The contract is therefore
parameterized by ``receipts_expected``: only when the profile emits receipts is a
landed write REQUIRED to carry exactly one. A spurious receipt (a receipt entry
whose op did not land) is a violation under ANY setting (a receipt is a record of
a LANDED write; one with no landed write is a lie the audit must see — write_receipt
§4). This keeps all 6 production profiles 0-delta: the receipt-emitting tree
profiles already emit exactly one receipt per landed write (the seam synthesizes
it on the same ``landed`` branch), and the non-emitting profiles set
``receipts_expected=False``.
"""

from dataclasses import dataclass
from typing import Literal, final

from lawvm.core.mutation_boundary import TreePaths, validate_tree_path
from lawvm.core.phase_result import Finding
from lawvm.core.write_receipt import WriteReceipt
from lawvm.substrate.canonical_json import JsonValue

__all__ = [
    "RECEIPT_TOTALITY_OBSERVED_FINDING_CODE",
    "RECEIPT_TOTALITY_REQUIRED_FINDING_CODE",
    "ReceiptTotalityMode",
    "ReceiptLedgerEntry",
    "ReceiptTotalityReport",
    "ReceiptTotalityFindingDetail",
    "check_receipt_totality",
]

#: The non-blocking observation code the contract emits when the landed-writes ↔
#: receipts bijection is broken (a landed write with no receipt, or a receipt with
#: no landed write). In explicit observe mode it is routed to the seam's separate
#: ``AppliedOp.observations`` lane, never to production ``findings``.
RECEIPT_TOTALITY_OBSERVED_FINDING_CODE = "APPLY.RECEIPT_TOTALITY_OBSERVED"

#: The strict-blocking violation twin of the observe code above. This is the
#: universal seam default for receipt-emitting profiles; the candidate state is
#: rolled back before return when this finding fires.
RECEIPT_TOTALITY_REQUIRED_FINDING_CODE = "APPLY.RECEIPT_TOTALITY_REQUIRED"

ReceiptTotalityMode = Literal["observe", "block"]
ReceiptTotalityFindingArm = Literal[
    "missing_receipt",
    "spurious_receipt",
    "footprint_mismatch",
    "unbound_receipt",
    "reused_receipt",
]


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReceiptLedgerEntry:
    """One per-op outcome in the accumulated receipt ledger.

    A thin, dependency-free record of what one ``apply_op`` call produced, so the
    totality contract can be run over the running ledger without reaching back
    into the full :class:`~lawvm.core.apply_seam.AppliedOp`:

    * ``op_id`` — the op's identity (for the witness detail; ``""`` when the op
      carried no id).
    * ``landed`` — whether the op landed a write (``AppliedOp.applied``). A landed
      write is the LHS of the bijection.
    * ``receipt`` — the synthesized :class:`WriteReceipt`, or ``None`` when the op
      landed no write OR ``profile.emit_receipts`` is ``False``. A receipt is the
      RHS of the bijection.
    """

    op_id: str
    landed: bool
    receipt: WriteReceipt | None = None
    # ``None`` leaves the path arm unasserted. That is not footprint
    # verification: ``ReceiptTotalityReport.footprint_verified`` stays false
    # for a landed receipt whose observation was omitted. A present tuple
    # must equal ``receipt.declared_footprint``.
    observed_changed_paths: TreePaths | None = None
    # Optional attempt/occurrence identity. Legacy ledgers omit it and are
    # not required to have globally unique ``op_id`` strings. When the caller
    # supplies a key, that attempt is the binding slot for its receipt.
    attempt_key: str | None = None

    def __post_init__(self) -> None:
        """Reject malformed per-op accounting records at the typed waist.

        ``check_receipt_totality`` deliberately treats the ledger as an audit
        record, so it must not coerce truthy values or accept a look-alike
        receipt.  A string such as ``"false"`` would otherwise count as a
        landed write, and an arbitrary non-``None`` object would count as a
        receipt; both silently corrupt the bijection the contract is meant to
        prove.  Keep the intentionally allowed empty ``op_id`` (the seam uses
        it when an operation has no id), but require the semantic fields to
        retain their declared types.
        """
        if not isinstance(self.op_id, str):
            raise TypeError("ReceiptLedgerEntry.op_id must be a string")
        if type(self.landed) is not bool:
            raise TypeError("ReceiptLedgerEntry.landed must be a boolean")
        if self.receipt is not None and not isinstance(self.receipt, WriteReceipt):
            raise TypeError(
                "ReceiptLedgerEntry.receipt must be a WriteReceipt or None"
            )
        if self.observed_changed_paths is not None:
            if type(self.observed_changed_paths) is not tuple:
                raise TypeError(
                    "ReceiptLedgerEntry.observed_changed_paths must be a tuple or None"
                )
            issues = tuple(
                issue
                for path in self.observed_changed_paths
                for issue in validate_tree_path(
                    path,
                    field_name="observed_changed_paths",
                )
            )
            if issues:
                raise ValueError("; ".join(issues))
        if self.attempt_key is not None:
            if type(self.attempt_key) is not str or not self.attempt_key:
                raise ValueError(
                    "ReceiptLedgerEntry.attempt_key must be a non-empty string or None"
                )


@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReceiptTotalityReport:
    """The result of running the receipt-totality contract over a ledger.

    * ``landed_writes`` — count of ledger entries that landed a write.
    * ``receipts`` — count of ledger entries carrying a receipt.
    * ``missing_receipt_op_ids`` — landed writes that carried NO receipt while
      ``receipts_expected`` (the bijection's missing-RHS arm).
    * ``spurious_receipt_op_ids`` — receipts whose op did NOT land a write (the
      bijection's spurious-RHS arm; a receipt with no landed write is a lie under
      ANY setting).
    * ``findings`` — one mode-owned finding per broken arm: a nonblocking
      observation in ``observe`` mode or a blocking violation in ``block`` mode.
    """

    landed_writes: int
    receipts: int
    missing_receipt_op_ids: tuple[str, ...]
    spurious_receipt_op_ids: tuple[str, ...]
    findings: tuple[Finding, ...]
    footprint_mismatch_op_ids: tuple[str, ...] = ()
    unbound_receipt_op_ids: tuple[str, ...] = ()
    reused_receipt_keys: tuple[str, ...] = ()
    footprint_unobserved_op_ids: tuple[str, ...] = ()
    footprint_verified: bool = False

    @property
    def is_total(self) -> bool:
        """Presence and attempt-binding bijection.

        This is not footprint verification. A landed receipt with no
        ``observed_changed_paths`` can still be presence-total.
        ``footprint_verified`` is the stronger claim, and it is false when
        that observation was omitted.
        """
        return (
            not self.missing_receipt_op_ids
            and not self.spurious_receipt_op_ids
            and not self.unbound_receipt_op_ids
            and not self.reused_receipt_keys
        )

    @property
    def account_violated(self) -> bool:
        """True when presence/binding failed or the footprint was not verified."""
        return not self.is_total or not self.footprint_verified


@final
@dataclass(frozen=True, slots=True, kw_only=True, match_args=False)
class ReceiptTotalityFindingDetail:
    """Typed detail carrier for one receipt-totality finding.

    The legacy ``Finding`` surface stores a mapping for compatibility, but the
    APPLY producer must not assemble that mapping while it is deciding which
    receipt-bijection arm broke.  This carrier owns the fields first; the
    explicit ``to_jsonable`` projection is the only compatibility boundary.
    """

    message: str
    arm: ReceiptTotalityFindingArm
    op_id: str
    jurisdiction: str
    owner: str

    def __post_init__(self) -> None:
        value = self.message
        if type(value) is not str:
            raise TypeError(
                "ReceiptTotalityFindingDetail.message must be a string"
            )
        value = self.op_id
        if type(value) is not str:
            raise TypeError(
                "ReceiptTotalityFindingDetail.op_id must be a string"
            )
        value = self.jurisdiction
        if type(value) is not str:
            raise TypeError(
                "ReceiptTotalityFindingDetail.jurisdiction must be a string"
            )
        value = self.owner
        if type(value) is not str:
            raise TypeError(
                "ReceiptTotalityFindingDetail.owner must be a string"
            )
        if not self.message:
            raise ValueError(
                "ReceiptTotalityFindingDetail.message must be non-empty"
            )
        if self.arm not in {
            "missing_receipt",
            "spurious_receipt",
            "footprint_mismatch",
            "unbound_receipt",
            "reused_receipt",
        }:
            raise ValueError(
                "ReceiptTotalityFindingDetail.arm must be missing_receipt, "
                "spurious_receipt, footprint_mismatch, unbound_receipt, "
                "or reused_receipt"
            )
        if self.owner != "apply_seam_receipt_totality":
            raise ValueError(
                "ReceiptTotalityFindingDetail.owner must be "
                "apply_seam_receipt_totality"
            )

    def to_jsonable(self) -> dict[str, JsonValue]:
        """Project the carrier onto the established ``Finding.detail`` shape."""
        return {
            "message": self.message,
            "arm": self.arm,
            "op_id": self.op_id,
            "jurisdiction": self.jurisdiction,
            "owner": self.owner,
        }


def _totality_finding(
    *,
    arm: ReceiptTotalityFindingArm,
    op_id: str,
    source_statute: str,
    jurisdiction: str,
    mode: ReceiptTotalityMode,
) -> Finding:
    """Build one mode-owned receipt-totality finding for a broken arm."""
    if arm == "missing_receipt":
        message = (
            "A state-mutating op landed a write through the universal apply seam "
            "but produced NO WriteReceipt while the profile emits receipts: a "
            "landed write with no receipt breaks the receipt-totality bijection "
            "(every landed write ⇒ exactly one receipt)."
        )
    elif arm == "footprint_mismatch":
        message = (
            "A WriteReceipt was synthesized for a landed write but its declared "
            "footprint is not the observed changed-path tuple: a receipt object "
            "whose paths omit the diff is not footprint correspondence and "
            "cannot leave the apply seam as a verified footprint."
        )
    elif arm == "unbound_receipt":
        message = (
            "A WriteReceipt was listed on a ledger attempt whose op id is not "
            "the receipt's op id: the receipt is not bound to that attempt."
        )
    elif arm == "reused_receipt":
        message = (
            "One WriteReceipt object or attempt key was reused for another "
            "ledger attempt: landed attempts and receipt objects are not a "
            "bijection. Legacy op_id strings are not required to be unique."
        )
    else:  # spurious_receipt
        message = (
            "A WriteReceipt was synthesized for an op that landed NO write through "
            "the universal apply seam: a receipt with no landed write breaks the "
            "receipt-totality bijection (no receipt without a landed write). "
            "A receipt without a landed write cannot leave the apply seam."
        )
    if mode == "observe":
        code = RECEIPT_TOTALITY_OBSERVED_FINDING_CODE
        role = "observation"
        blocking = False
    else:
        code = RECEIPT_TOTALITY_REQUIRED_FINDING_CODE
        role = "violation"
        blocking = True
    detail = ReceiptTotalityFindingDetail(
        message=message,
        arm=arm,
        op_id=op_id,
        jurisdiction=jurisdiction,
        owner="apply_seam_receipt_totality",
    )
    return Finding(
        kind=code,
        role=role,
        stage="apply",
        blocking=blocking,
        source_statute=source_statute,
        detail=detail.to_jsonable(),
    )


def check_receipt_totality(
    ledger: tuple[ReceiptLedgerEntry, ...],
    *,
    receipts_expected: bool,
    source_statute: str = "",
    jurisdiction: str = "",
    mode: ReceiptTotalityMode = "observe",
) -> ReceiptTotalityReport:
    """Run the receipt-totality contract over an accumulated per-op ledger.

    The contract asserts *landed-writes ↔ receipts is a bijection* over the
    ledger — the receipt analogue of coverage-totality:

    * **missing receipt** (the missing-RHS arm) — a ledger entry that ``landed`` a
      write but carries no ``receipt``. This is a violation ONLY when
      ``receipts_expected`` (the profile emits receipts): a profile with
      ``emit_receipts=False`` intentionally lands writes with no receipt, which is
      a declared no-receipt fold, not a broken bijection.
    * **spurious receipt** (the spurious-RHS arm) — a ledger entry carrying a
      ``receipt`` whose op did NOT ``land`` a write. A receipt is the record of a
      LANDED write (write_receipt §4); one with no landed write is a lie the audit
      must see, so it is a violation under ANY ``receipts_expected`` setting.
    * **footprint mismatch** — a receipt whose ``declared_footprint`` is not the
      entry's observed changed-path tuple. This is footprint correspondence,
      not presence totality. ``observed_changed_paths is None`` does not count
      as verified.
    * **unbound receipt** — ``receipt.op_id`` is not the entry's ``op_id``.
      The receipt for op A listed on attempt B is not total. This does not
      require legacy ``op_id`` strings to be unique across entries.
    * **reused receipt** — one receipt object, or one supplied ``attempt_key``,
      is used for more than one entry. Distinct receipt objects may share an
      ``op_id``.

    Returns a :class:`ReceiptTotalityReport` carrying the per-arm op-id witnesses
    and one finding per broken arm. ``mode="observe"`` emits the nonblocking
    audit code; ``mode="block"`` emits the strict violation code consumed by the
    canonical seam rollback. A receipt-total ledger yields an empty ``findings``
    tuple. The function is pure and never imports a frontend.
    """
    if mode not in {"observe", "block"}:
        raise ValueError("receipt totality mode must be observe or block")
    if type(receipts_expected) is not bool:
        raise TypeError("receipts_expected must be a boolean")

    # Keep the typed waist explicit. Without this check a look-alike object can
    # reach the accounting loop and fail with an incidental ``AttributeError``
    # (or contribute fields with the wrong semantics). The report is meaningful
    # only for records produced by the ``ReceiptLedgerEntry`` carrier itself.
    entries = tuple(ledger)
    for index, entry in enumerate(entries):
        if not isinstance(entry, ReceiptLedgerEntry):
            raise TypeError(
                "receipt ledger entries must be ReceiptLedgerEntry instances "
                f"(index {index} was {type(entry).__name__})"
            )

    landed_writes = sum(1 for e in entries if e.landed)
    receipts = sum(1 for e in entries if e.receipt is not None)

    missing_receipt_op_ids: list[str] = []
    spurious_receipt_op_ids: list[str] = []
    footprint_mismatch_op_ids: list[str] = []
    footprint_unobserved_op_ids: list[str] = []
    unbound_receipt_op_ids: list[str] = []
    reused_receipt_keys: list[str] = []
    seen_attempt_keys: set[str] = set()
    seen_receipt_objects: dict[int, str] = {}
    for entry in entries:
        has_receipt = entry.receipt is not None
        if entry.attempt_key is not None:
            if entry.attempt_key in seen_attempt_keys:
                reused_receipt_keys.append(entry.attempt_key)
            else:
                seen_attempt_keys.add(entry.attempt_key)
        if entry.landed and not has_receipt and receipts_expected:
            missing_receipt_op_ids.append(entry.op_id)
        elif has_receipt and not entry.landed:
            spurious_receipt_op_ids.append(entry.op_id)
        if has_receipt and entry.receipt is not None:
            if entry.receipt.op_id != entry.op_id:
                unbound_receipt_op_ids.append(entry.op_id)
            receipt_token = id(entry.receipt)
            prior_key = seen_receipt_objects.get(receipt_token)
            binding_key = entry.attempt_key or entry.op_id
            if prior_key is not None:
                reused_receipt_keys.append(binding_key)
            else:
                seen_receipt_objects[receipt_token] = binding_key
            if entry.landed and entry.observed_changed_paths is None:
                footprint_unobserved_op_ids.append(entry.op_id)
            elif (
                entry.landed
                and entry.observed_changed_paths is not None
                and tuple(dict.fromkeys(entry.receipt.declared_footprint))
                != tuple(dict.fromkeys(entry.observed_changed_paths))
            ):
                footprint_mismatch_op_ids.append(entry.op_id)

    landed_receipts = tuple(
        entry for entry in entries if entry.landed and entry.receipt is not None
    )
    footprint_verified = not landed_receipts or (
        not footprint_unobserved_op_ids and not footprint_mismatch_op_ids
    )

    findings: list[Finding] = []
    for op_id in missing_receipt_op_ids:
        findings.append(
            _totality_finding(
                arm="missing_receipt",
                op_id=op_id,
                source_statute=source_statute,
                jurisdiction=jurisdiction,
                mode=mode,
            )
        )
    for op_id in spurious_receipt_op_ids:
        findings.append(
            _totality_finding(
                arm="spurious_receipt",
                op_id=op_id,
                source_statute=source_statute,
                jurisdiction=jurisdiction,
                mode=mode,
            )
        )
    for op_id in footprint_mismatch_op_ids:
        findings.append(
            _totality_finding(
                arm="footprint_mismatch",
                op_id=op_id,
                source_statute=source_statute,
                jurisdiction=jurisdiction,
                mode=mode,
            )
        )
    for op_id in unbound_receipt_op_ids:
        findings.append(
            _totality_finding(
                arm="unbound_receipt",
                op_id=op_id,
                source_statute=source_statute,
                jurisdiction=jurisdiction,
                mode=mode,
            )
        )
    for key in reused_receipt_keys:
        findings.append(
            _totality_finding(
                arm="reused_receipt",
                op_id=key,
                source_statute=source_statute,
                jurisdiction=jurisdiction,
                mode=mode,
            )
        )

    return ReceiptTotalityReport(
        landed_writes=landed_writes,
        receipts=receipts,
        missing_receipt_op_ids=tuple(missing_receipt_op_ids),
        spurious_receipt_op_ids=tuple(spurious_receipt_op_ids),
        findings=tuple(findings),
        footprint_mismatch_op_ids=tuple(footprint_mismatch_op_ids),
        unbound_receipt_op_ids=tuple(unbound_receipt_op_ids),
        reused_receipt_keys=tuple(reused_receipt_keys),
        footprint_unobserved_op_ids=tuple(footprint_unobserved_op_ids),
        footprint_verified=footprint_verified,
    )
