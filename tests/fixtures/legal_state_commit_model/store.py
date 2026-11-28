"""Historical exact-head/generation CAS mechanism model.

The fixture exercises one namespace-shaped commit: read exact head and
generation, bind supplied transition inputs, reconstruct the model account,
compare-and-swap the head, and publish state + write-receipt + account + new
head as one recoverable bundle. History is append-only. Historical validity
is distinct from current-authority disposition; neither is legal/official
finality or portable mutation permission. This is not a maintained production
commit owner or qualification of the production transition path.

The model uses the maintained ``SemanticStreamStore`` append/CAS substrate;
the substrate sees only opaque bytes and linkage.
"""

from collections.abc import Callable, Mapping, Sequence
from enum import StrEnum
import hashlib
import json
from pathlib import Path

from .account import reconstruct_transition_account
from .carriers import (
    SCHEMA_COMMIT_BUNDLE,
    LegalStateAuthorityDisposition,
    LegalStateCommitBundle,
    LegalStateCommitOutcome,
    LegalStateCommitReceipt,
    LegalStateCommitStatus,
    LegalStateDependencyHeadRef,
    LegalStateEventDisposition,
    LegalStateHistoryEventView,
    LegalStateHistoryValidity,
    LegalStateNamespaceHead,
    LegalStateRecoveredNamespace,
    LegalStateStaleHead,
    LegalStateTransitionAccount,
    LegalStateTransitionBinding,
    bundle_from_canonical_dict,
)
from lawvm.core.promotion_chain_carriers.hashing import (
    canonical_json_bytes,
    is_content_hash,
)
from lawvm.core.semantic_stream_store import (
    SemanticStoreFault,
    SemanticStoreFaultPhase,
    SemanticStoreHeadConflict,
    SemanticStoreLostResponse,
    SemanticStreamAppendRequest,
    SemanticStreamCommitReceipt,
    SemanticStreamStore,
)
from lawvm.core.utc_clock import Clock


STREAM_PREFIX = "lawvm.legal_state.namespace:"
COMMIT_ACTOR = "lawvm.legal_state_commit"


class LegalStateCommitFaultPhase(StrEnum):
    """Fault-injection boundaries for crash-recovery conformance."""

    BEFORE_CAS = "before_cas"
    AFTER_CAS = "after_cas"


class LegalStateCommitFault(RuntimeError):
    """Test-only injected failure at an explicit publication boundary."""

    def __init__(self, phase: LegalStateCommitFaultPhase) -> None:
        if type(phase) is not LegalStateCommitFaultPhase:
            raise TypeError("phase must be LegalStateCommitFaultPhase")
        self.phase = phase
        super().__init__(f"legal-state commit fault at {phase.value}")


class _CommitBundleCodec:
    """Codec for the single recoverable commit-bundle object."""

    schema_id = SCHEMA_COMMIT_BUNDLE

    def encode(self, value: LegalStateCommitBundle) -> bytes:
        if type(value) is not LegalStateCommitBundle:
            raise TypeError("codec encodes LegalStateCommitBundle only")
        return canonical_json_bytes(value.to_canonical_dict())

    def decode(self, payload: bytes) -> LegalStateCommitBundle:
        if type(payload) is not bytes:
            raise TypeError("codec decode requires bytes")
        loaded = json.loads(payload.decode("utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("commit bundle payload must be a mapping")
        return bundle_from_canonical_dict(loaded)


def _namespace_stream_id(namespace_id: str) -> str:
    if type(namespace_id) is not str or not namespace_id.strip():
        raise ValueError("namespace_id must be non-empty text")
    return f"{STREAM_PREFIX}{namespace_id.strip()}"


def _require_live_dependency_heads(
    bound: Sequence[LegalStateDependencyHeadRef],
    live: Mapping[str, str],
) -> None:
    """Reject commit when any bound dependency head is stale versus live heads."""

    for item in bound:
        live_head = live.get(item.dependency_id)
        if live_head is None:
            raise ValueError(
                f"dependency {item.dependency_id!r} has no live head for recheck"
            )
        if type(live_head) is not str or not is_content_hash(live_head):
            raise ValueError(
                f"live dependency head for {item.dependency_id!r} must be a content hash"
            )
        if live_head != item.head_hash:
            raise ValueError(
                f"dependency {item.dependency_id!r} head is stale: "
                f"bound={item.head_hash!r} live={live_head!r}"
            )


class LegalStateCommitStore:
    """Model-only transition/commit mechanism over one process-local DB."""

    def __init__(
        self,
        path: Path,
        *,
        clock: Clock,
        fault_injector: Callable[[LegalStateCommitFaultPhase], None] | None = None,
    ) -> None:
        self._codec = _CommitBundleCodec()
        self._path = path

        def _bridge(phase: SemanticStoreFaultPhase) -> None:
            if fault_injector is None:
                return
            mapped = (
                LegalStateCommitFaultPhase.BEFORE_CAS
                if phase is SemanticStoreFaultPhase.BEFORE_CAS
                else LegalStateCommitFaultPhase.AFTER_CAS
            )
            try:
                fault_injector(mapped)
            except LegalStateCommitFault as error:
                raise SemanticStoreFault(
                    phase=SemanticStoreFaultPhase.BEFORE_CAS
                    if error.phase is LegalStateCommitFaultPhase.BEFORE_CAS
                    else SemanticStoreFaultPhase.AFTER_CAS
                ) from error

        self._store = SemanticStreamStore(
            path,
            clock=clock,
            fault_injector=_bridge if fault_injector is not None else None,
        )

    def close(self) -> None:
        self._store.close()

    def read_head(self, *, namespace_id: str) -> LegalStateNamespaceHead:
        stream = self._store.read_head(stream_id=_namespace_stream_id(namespace_id))
        return LegalStateNamespaceHead(
            namespace_id=namespace_id,
            head_hash=stream.head_hash,
            generation=stream.generation,
        )

    def commit_transition(
        self,
        *,
        binding: LegalStateTransitionBinding,
        account: LegalStateTransitionAccount,
        write_receipt_root: str,
        idempotency_key: str,
        live_dependency_heads: Mapping[str, str] | None = None,
    ) -> LegalStateCommitOutcome:
        """CAS-publish one complete transition or return a typed stale-head."""

        if type(binding) is not LegalStateTransitionBinding:
            raise TypeError("binding must be LegalStateTransitionBinding")
        if type(account) is not LegalStateTransitionAccount:
            raise TypeError("account must be LegalStateTransitionAccount")
        if account.binding_root != binding.binding_root:
            return LegalStateCommitOutcome(
                commit_status=LegalStateCommitStatus.REJECTED,
                rejection_detail="account.binding_root does not match binding",
            )
        if type(write_receipt_root) is not str or not is_content_hash(write_receipt_root):
            return LegalStateCommitOutcome(
                commit_status=LegalStateCommitStatus.REJECTED,
                rejection_detail="write_receipt_root must be a sha256 content hash",
            )
        if write_receipt_root not in account.receipt_roots:
            return LegalStateCommitOutcome(
                commit_status=LegalStateCommitStatus.REJECTED,
                rejection_detail="write_receipt_root missing from account.receipt_roots",
            )
        if live_dependency_heads is not None:
            try:
                _require_live_dependency_heads(
                    binding.source_dependency_heads, live_dependency_heads
                )
            except ValueError as error:
                return LegalStateCommitOutcome(
                    commit_status=LegalStateCommitStatus.REJECTED,
                    rejection_detail=str(error)[:400],
                )

        bundle = LegalStateCommitBundle(
            binding=binding,
            account=account,
            state_root=binding.candidate_state_root,
            write_receipt_root=write_receipt_root,
        )
        payload = self._codec.encode(bundle)
        object_id = "sha256:" + hashlib.sha256(payload).hexdigest()
        reference = self._store.put_object(
            schema_id=self._codec.schema_id,
            object_id=object_id,
            payload=payload,
        )
        request = SemanticStreamAppendRequest(
            stream_id=_namespace_stream_id(binding.namespace_id),
            expected_head_hash=binding.expected_head_hash,
            expected_generation=binding.expected_generation,
            record=reference,
            idempotency_key=idempotency_key,
            actor=COMMIT_ACTOR,
        )
        try:
            receipt = self._store.append(request)
        except SemanticStoreHeadConflict as error:
            return LegalStateCommitOutcome(
                commit_status=LegalStateCommitStatus.STALE_HEAD,
                stale_head=LegalStateStaleHead(
                    namespace_id=binding.namespace_id,
                    expected_head_hash=error.expected_head_hash,
                    expected_generation=error.expected_generation,
                    actual_head_hash=error.actual_head_hash,
                    actual_generation=error.actual_generation,
                ),
            )
        except SemanticStoreLostResponse as error:
            # CAS completed; surface the durable receipt rather than a split.
            return self._outcome_from_stream_receipt(error.receipt, bundle)
        except SemanticStoreFault as error:
            raise LegalStateCommitFault(
                LegalStateCommitFaultPhase.BEFORE_CAS
                if error.phase is SemanticStoreFaultPhase.BEFORE_CAS
                else LegalStateCommitFaultPhase.AFTER_CAS
            ) from error
        return self._outcome_from_stream_receipt(receipt, bundle)

    def recover_namespace(self, *, namespace_id: str) -> LegalStateRecoveredNamespace:
        """Return complete old (empty/prior head) or complete new publication.

        A recovered non-empty head always carries the full commit bundle
        (state + receipt + account).  Partial publications cannot become head.
        """

        head = self.read_head(namespace_id=namespace_id)
        if head.head_hash is None:
            return LegalStateRecoveredNamespace(head=head, current_event=None)
        events = self._store.rebuild_projection(
            stream_id=_namespace_stream_id(namespace_id)
        )
        if not events:
            raise RuntimeError("namespace head exists but history projection is empty")
        latest = events[-1]
        if latest.event_hash != head.head_hash or latest.generation != head.generation:
            raise RuntimeError("namespace head does not match latest history event")
        payload = self._store.read_object(
            schema_id=latest.record.schema_id,
            object_id=latest.record.object_id,
        )
        bundle = self._codec.decode(payload)
        event = LegalStateHistoryEventView(
            namespace_id=namespace_id,
            generation=latest.generation,
            event_hash=latest.event_hash,
            previous_head_hash=latest.previous_head_hash,
            bundle=bundle,
            committed_at=latest.committed_at,
        )
        return LegalStateRecoveredNamespace(head=head, current_event=event)

    def read_history(self, *, namespace_id: str) -> tuple[LegalStateHistoryEventView, ...]:
        events = self._store.rebuild_projection(
            stream_id=_namespace_stream_id(namespace_id)
        )
        out: list[LegalStateHistoryEventView] = []
        for event in events:
            payload = self._store.read_object(
                schema_id=event.record.schema_id,
                object_id=event.record.object_id,
            )
            bundle = self._codec.decode(payload)
            out.append(
                LegalStateHistoryEventView(
                    namespace_id=namespace_id,
                    generation=event.generation,
                    event_hash=event.event_hash,
                    previous_head_hash=event.previous_head_hash,
                    bundle=bundle,
                    committed_at=event.committed_at,
                )
            )
        return tuple(out)

    def dispose_event(
        self, *, namespace_id: str, event_hash: str
    ) -> LegalStateEventDisposition:
        """Distinguish historical recording from current-authority headship."""

        if type(event_hash) is not str or not is_content_hash(event_hash):
            raise ValueError("event_hash must be a sha256 content hash")
        head = self.read_head(namespace_id=namespace_id)
        history = self.read_history(namespace_id=namespace_id)
        recorded = any(event.event_hash == event_hash for event in history)
        if not recorded:
            return LegalStateEventDisposition(
                event_hash=event_hash,
                history_validity=LegalStateHistoryValidity.ABSENT,
                authority_disposition=LegalStateAuthorityDisposition.NOT_CURRENT,
            )
        if head.head_hash == event_hash:
            authority = LegalStateAuthorityDisposition.CURRENT
        else:
            authority = LegalStateAuthorityDisposition.SUPERSEDED
        return LegalStateEventDisposition(
            event_hash=event_hash,
            history_validity=LegalStateHistoryValidity.RECORDED,
            authority_disposition=authority,
        )

    def _outcome_from_stream_receipt(
        self,
        receipt: SemanticStreamCommitReceipt,
        bundle: LegalStateCommitBundle,
    ) -> LegalStateCommitOutcome:
        return LegalStateCommitOutcome(
            commit_status=LegalStateCommitStatus.COMMITTED,
            receipt=LegalStateCommitReceipt(
                namespace_id=bundle.binding.namespace_id,
                generation=receipt.generation,
                head_hash=receipt.head_hash,
                event_hash=receipt.event_hash,
                bundle_root=bundle.bundle_root,
                account_root=bundle.account.account_root,
                state_root=bundle.state_root,
                write_receipt_root=bundle.write_receipt_root,
                binding_root=bundle.binding.binding_root,
                idempotency_key=receipt.idempotency_key,
                committed_at=receipt.committed_at,
                replayed=receipt.replayed,
            ),
        )


def build_commit_bundle(
    *,
    binding: LegalStateTransitionBinding,
    applied_write_roots: Sequence[str] = (),
    declared_no_op_roots: Sequence[str] = (),
    tombstone_roots: Sequence[str] = (),
    rejection_roots: Sequence[str] = (),
    residual_roots: Sequence[str] = (),
    receipt_roots: Sequence[str],
    observed_write_roots: Sequence[str] = (),
    write_receipt_root: str,
) -> tuple[LegalStateTransitionAccount, LegalStateCommitBundle]:
    """Reconstruct account and assemble the recoverable publication bundle."""

    account = reconstruct_transition_account(
        binding,
        applied_write_roots=applied_write_roots,
        declared_no_op_roots=declared_no_op_roots,
        tombstone_roots=tombstone_roots,
        rejection_roots=rejection_roots,
        residual_roots=residual_roots,
        receipt_roots=receipt_roots,
        observed_write_roots=observed_write_roots,
    )
    bundle = LegalStateCommitBundle(
        binding=binding,
        account=account,
        state_root=binding.candidate_state_root,
        write_receipt_root=write_receipt_root,
    )
    return account, bundle


__all__ = [
    "COMMIT_ACTOR",
    "STREAM_PREFIX",
    "LegalStateCommitFault",
    "LegalStateCommitFaultPhase",
    "LegalStateCommitStore",
    "build_commit_bundle",
]
