"""``lawvm.legal_relation_edge.v0`` — the universal proof-graded relation edge.

Spec: ``DISTRIBUTABLE_LAW_SUBSTRATE_DESIGN.md §25``. The
substrate is not a compressed statute store; it is a **typed, proof-labeled
relation graph over legal text-state**. References (§14), amendment transitions,
lineage/renumber, incorporation, derivation, kinship, transposition, and
proposal branches all become **profiles** of ONE core relation algebra — not
special architectures.

**Hard invariant (the firewall, made enforceable): no relation edge may be
stronger than its evidence class.** ``kinship`` must never behave like
``verified_textual_derivation``; ``source_claimed_transposition`` must never
behave like ``conformance_assessment``. The enums in this module are inert
labels until :func:`edge_authority_violation` (a pure function) FORBIDS illegal
``(authority_plane, verification_level)`` combinations — and until the checker's
``_check_relation_edge_authority`` L-check turns a violation into a hard
``INVALID_EDGE_AUTHORITY`` integrity failure. That, not the vocabulary, is where
the firewall actually bites (§25.3): the edge-level analog of the
"silent divergence = type error" spine.

The edge id is content-addressed exactly like every other substrate object: it
is ``LeafHash("legal_relation_edge", body_without_edge_id)`` (§1.3 — the id is
never a member of the body it hashes), mirroring the ``content_leaf_hash`` /
``resolution_id`` pattern. The module is jurisdiction-NEUTRAL — ``corpus_version``
/ ``branch_id`` / ``policy_id`` are plain strings, never imported P1 objects.

The §14 cross-work reference resolution (:func:`lawvm.substrate.corpus
.make_cross_work_resolution`) is the FIRST profile of this edge (§25.4 —
extraction, not greenfield): its ``authority.surface_only=True,
effect_execution_authorization=False`` posture maps to ``authority_plane=surface`` +
``verification_level=registry_resolved`` + ``effect_execution_authorization=false``, a
combination the legality matrix ACCEPTS.
"""

import enum
import inspect
import os
import sys
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from lawvm.substrate.canonical_json import JsonValue
from lawvm.substrate.roots import leaf_hash

SCHEMA_RELATION_EDGE = "lawvm.legal_relation_edge.v0"
_DOMAIN_RELATION_EDGE = "legal_relation_edge"

class DerivationResidualProtocol(Protocol):
    """Minimal typed seam for residuals retained by derivation exporters.

    Finland and substrate/model-code producers own distinct concrete residual
    dataclasses.  The export carrier accepts both through this structural seam;
    the exporter still performs an exact concrete-type check before projection.
    """

    @property
    def kind(self) -> str: ...
    @property
    def detail(self) -> str: ...

    def to_json(self) -> dict[str, JsonValue]:
        """Return the canonical, self-evidencing residual payload."""


# --------------------------------------------------------------------------- #
# Closed enums (§25.1) — typed vocabularies, never stringly-typed dicts        #
# crossing the boundary. ``str``-valued ``Enum`` so a body field is a plain    #
# JSON string while the producer side is type-checked.                         #
# --------------------------------------------------------------------------- #


class RelationKind(enum.Enum):
    """The edge taxonomy (§25.2) — proof grades, not vibes."""

    SAME_CONTENT = "same_content"
    CITATION = "citation"
    INCORPORATES_BY_REFERENCE = "incorporates_by_reference"
    VERIFIED_TEXTUAL_DERIVATION = "verified_textual_derivation"
    SOURCE_CLAIMED_TRANSPOSITION = "source_claimed_transposition"
    CONFORMANCE_ASSESSMENT = "conformance_assessment"
    TIMELINESS_FACT = "timeliness_fact"
    KINSHIP = "kinship"
    BRANCH_DERIVATION = "branch_derivation"


class TargetSetSemantics(enum.Enum):
    """What the ``target_set`` MEANS (§25.1) — never an implicit convention."""

    SINGLE = "single"
    ALL_VALID = "all_valid"
    CANDIDATE_AMBIGUITY = "candidate_ambiguity"
    OPEN = "open"
    NO_ENUMERABLE_EXTENSION = "no_enumerable_extension"


class AuthorityPlane(enum.Enum):
    """Which plane the edge speaks for (§25.1). ``legal_state`` is the only
    plane that asserts the operative law; the rest are evidence / surface /
    overlay / projection planes that must NEVER masquerade as legal state."""

    LEGAL_STATE = "legal_state"
    SURFACE = "surface"
    EVIDENCE = "evidence"
    OVERLAY = "overlay"
    PROJECTION = "projection"


class VerificationLevel(enum.Enum):
    """The evidence class backing the edge (§25.1). The legality matrix binds
    this against :class:`AuthorityPlane` — a strong plane demands a strong
    evidence class, and a weak evidence class is barred from a strong plane."""

    HASH_IDENTITY = "hash_identity"
    SOURCE_ASSERTED = "source_asserted"
    REPLAY_VERIFIED = "replay_verified"
    DELTA_VERIFIED = "delta_verified"
    DATE_COMPUTABLE = "date_computable"
    REGISTRY_RESOLVED = "registry_resolved"
    INDUCED_SIMILARITY = "induced_similarity"
    EXTERNAL_ASSESSMENT = "external_assessment"
    UNVERIFIED = "unverified"


class EdgeStatus(enum.Enum):
    """The edge's resolution status (§25.1) — mirrors the §14 resolution
    statuses so the reference profile keeps its behavior unchanged (§25.4)."""

    RESOLVED = "resolved"
    QUALIFIED = "qualified"
    AMBIGUOUS = "ambiguous"
    OPEN = "open"
    BLOCKED = "blocked"
    UNSUPPORTED = "unsupported"


class DeltaVerificationStatus(enum.Enum):
    """Closed outcomes for one independently checked endpoint delta.

    ``VERIFIED`` is the only outcome that can support a derivation relation.
    The remaining outcomes are retained evidence/residual rows; they never
    become relation edges and never authorize structural replay.
    """

    VERIFIED = "verified"
    MISMATCH = "mismatch"
    UNAVAILABLE = "unavailable"
    AMBIGUOUS = "ambiguous"
    RESIDUAL = "residual"


# Positive delta evidence has two deliberate producer owners in this bounded
# tranche.  The owner check is a producer-boundary check, not a replay permit:
# those modules must still validate their concrete endpoint values and replay
# script before calling the mint seam below.  Keeping the owner names here
# avoids exporting a reusable object token that can be copied into an
# object-new forged witness.
_DELTA_PRODUCER_MODULES: frozenset[str] = frozenset(
    {
        "lawvm.finland.references.derivation_edges",
        "lawvm.substrate.model_code_derivation",
    }
)


@dataclass(frozen=True, slots=True, match_args=False)
class _DeltaReplayProfile:
    """Canonical replay/root recipe for one bounded textual producer."""

    checker_id: str
    value_root_profile: str
    value_root_domain: str
    text_hash_domain: str
    script_domain: str
    source_hash_key: str
    target_hash_key: str


_DELTA_REPLAY_PROFILES: dict[str, _DeltaReplayProfile] = {
    "fi_textual_copy_v1": _DeltaReplayProfile(
        checker_id="lawvm.fi.derivation_edges.delta_checker",
        value_root_profile="fi_provision_value_v1",
        value_root_domain="fi_derivation_provision_value",
        text_hash_domain="fi_derivation_text",
        script_domain="fi_derivation_edit_script",
        source_hash_key="source_text_hash",
        target_hash_key="target_text_hash",
    ),
    "model_code_textual_copy_v1": _DeltaReplayProfile(
        checker_id="lawvm.substrate.model_code_derivation.delta_checker",
        value_root_profile="model_code_provision_value_v1",
        value_root_domain="model_code_derivation_provision_value",
        text_hash_domain="model_code_text",
        script_domain="model_code_edit_script",
        source_hash_key="baseline_text_hash",
        target_hash_key="sibling_text_hash",
    ),
}


def _make_delta_producer_code_registry() -> tuple[
    Callable[[str, tuple[object, ...]], None],
    Callable[[str, object], bool],
]:
    """Keep the positive-evidence caller set closed after producer import.

    A module name and source filename are evidence of location, not proof that a
    particular frame crossed the producer's checked-replay seam.  The two
    bounded producers register the exact function code objects that may reach
    the private mint seams once their modules have finished loading.  The
    registry is one-shot per producer, so a dynamically compiled function cannot
    install itself later by spoofing ``__name__``/``__file__`` or by adding an
    entry to the producer module namespace.
    """

    code_by_module: dict[str, frozenset[object]] = {}

    def register(module_name: str, seam_functions: tuple[object, ...]) -> None:
        frame = inspect.currentframe()
        caller = frame.f_back if frame is not None else None
        if caller is None or caller.f_globals.get("__name__") != module_name:
            raise TypeError("DELTA_PRODUCER_REGISTRATION_OWNER_INVALID")
        if module_name not in _DELTA_PRODUCER_MODULES:
            raise TypeError("DELTA_PRODUCER_REGISTRATION_MODULE_INVALID")
        if module_name in code_by_module:
            raise TypeError("DELTA_PRODUCER_REGISTRATION_DUPLICATE")
        module = sys.modules.get(module_name)
        module_file = getattr(module, "__file__", None)
        module_spec = getattr(module, "__spec__", None)
        module_loader = getattr(module, "__loader__", None)
        module_origin = getattr(module_spec, "origin", None)
        if (
            module is None
            or type(module_file) is not str
            or caller.f_globals is not vars(module)
            or os.path.realpath(caller.f_code.co_filename)
            != os.path.realpath(module_file)
            or module_spec is None
            or getattr(module_spec, "name", None) != module_name
            or type(module_origin) is not str
            or os.path.realpath(module_origin) != os.path.realpath(module_file)
            or module_loader is None
            or getattr(module_spec, "loader", None) is not module_loader
        ):
            raise TypeError("DELTA_PRODUCER_REGISTRATION_SOURCE_INVALID")
        if type(seam_functions) is not tuple or not seam_functions:
            raise TypeError("DELTA_PRODUCER_REGISTRATION_SEAMS_INVALID")
        codes: list[object] = []
        for function in seam_functions:
            if not inspect.isfunction(function) or function.__module__ != module_name:
                raise TypeError("DELTA_PRODUCER_REGISTRATION_SEAM_INVALID")
            if function.__globals__ is not vars(module):
                raise TypeError("DELTA_PRODUCER_REGISTRATION_GLOBALS_INVALID")
            if os.path.realpath(function.__code__.co_filename) != os.path.realpath(module_file):
                raise TypeError("DELTA_PRODUCER_REGISTRATION_FILENAME_INVALID")
            if module.__dict__.get(function.__name__) is not function:
                raise TypeError("DELTA_PRODUCER_REGISTRATION_BINDING_INVALID")
            codes.append(function.__code__)
        code_by_module[module_name] = frozenset(codes)

    def is_registered(module_name: str, code: object) -> bool:
        return code in code_by_module.get(module_name, frozenset())

    return register, is_registered


(_register_delta_producer, _is_registered_delta_producer_code) = (
    _make_delta_producer_code_registry()
)

def _producer_module_from_caller(*, skip: int) -> str:
    """Return the exact producer module at a private mint boundary.

    ``skip`` counts frames above this helper.  A missing/non-string module is a
    typed boundary failure rather than a permissive fallback.  This is kept
    local to the two positive-evidence seams; ordinary relation construction is
    not caller-sensitive.
    """

    frame = inspect.currentframe()
    for _ in range(skip):
        if frame is None:
            raise TypeError("DELTA_PRODUCER_OWNER_UNAVAILABLE: caller frame is absent")
        frame = frame.f_back
    if frame is None:
        raise TypeError("DELTA_PRODUCER_OWNER_UNAVAILABLE: caller frame is absent")
    module_name = frame.f_globals.get("__name__")
    if type(module_name) is not str or module_name not in _DELTA_PRODUCER_MODULES:
        raise TypeError(
            "DELTA_PRODUCER_OWNER_INVALID: positive delta evidence may only be "
            "minted by its registered producer"
        )
    module = sys.modules.get(module_name)
    module_file = getattr(module, "__file__", None)
    module_spec = getattr(module, "__spec__", None)
    module_loader = getattr(module, "__loader__", None)
    module_origin = getattr(module_spec, "origin", None)
    frame_file = frame.f_code.co_filename
    if (
        module is None
        or type(module_file) is not str
        or type(frame_file) is not str
        or os.path.realpath(module_file) != os.path.realpath(frame_file)
        or module_spec is None
        or getattr(module_spec, "name", None) != module_name
        or type(module_origin) is not str
        or os.path.realpath(module_origin) != os.path.realpath(module_file)
        or module_loader is None
        or getattr(module_spec, "loader", None) is not module_loader
    ):
        raise TypeError(
            "DELTA_PRODUCER_OWNER_INVALID: positive delta evidence must cross "
            "the loaded producer module's source seam"
        )
    if not _is_registered_delta_producer_code(module_name, frame.f_code):
        raise TypeError(
            "DELTA_PRODUCER_OWNER_INVALID: positive delta evidence caller is "
            "not an import-registered producer seam"
        )
    return module_name


def _make_delta_carrier_registry() -> tuple[
    Callable[["DeltaVerificationWitness", str, str], None],
    Callable[["DeltaVerificationAssessment", str, str, "DeltaVerificationWitness"], None],
    Callable[["DeltaVerificationWitness", str], bool],
    Callable[["DeltaVerificationAssessment", str], bool],
    Callable[["DerivationEvidenceRelation", str, str], None],
    Callable[["DerivationEvidenceRelation", str], bool],
]:
    """Build private producer-registration closures.

    The maps live in a closure rather than as mutable module globals and retain
    only weak references to positive carriers.  Registration closures accept
    calls only from a registered producer frame, so importing a helper cannot
    inject an object-new carrier.  Negative assessments do not need
    registration: they are public residual evidence and are revalidated by
    value at every projection boundary.
    """

    witnesses: dict[
        int, tuple[weakref.ReferenceType["DeltaVerificationWitness"], str]
    ] = {}
    assessments: dict[
        int,
        tuple[
            weakref.ReferenceType["DeltaVerificationAssessment"],
            str,
            str,
            str,
        ],
    ] = {}
    relations: dict[
        int,
        tuple[weakref.ReferenceType["DerivationEvidenceRelation"], str, str],
    ] = {}

    def register_witness(
        value: "DeltaVerificationWitness", owner: str, fingerprint: str
    ) -> None:
        if _producer_module_from_caller(skip=3) != owner:
            raise TypeError("DELTA_WITNESS_REGISTRATION_OWNER_INVALID")
        key = id(value)

        def remove(reference: weakref.ReferenceType["DeltaVerificationWitness"]) -> None:
            entry = witnesses.get(key)
            if entry is not None and entry[0] is reference:
                del witnesses[key]

        witnesses[key] = (weakref.ref(value, remove), fingerprint)

    def register_assessment(
        value: "DeltaVerificationAssessment",
        owner: str,
        fingerprint: str,
        witness: "DeltaVerificationWitness",
    ) -> None:
        if _producer_module_from_caller(skip=3) != owner:
            raise TypeError("DELTA_ASSESSMENT_REGISTRATION_OWNER_INVALID")
        key = id(value)
        witness_fingerprint = witness._registry_fingerprint()

        def remove(reference: weakref.ReferenceType["DeltaVerificationAssessment"]) -> None:
            entry = assessments.get(key)
            if entry is not None and entry[0] is reference:
                del assessments[key]

        assessments[key] = (
            weakref.ref(value, remove),
            fingerprint,
            witness_fingerprint,
            owner,
        )

    def is_registered_witness(
        value: "DeltaVerificationWitness", fingerprint: str
    ) -> bool:
        entry = witnesses.get(id(value))
        return (
            entry is not None
            and entry[0]() is value
            and entry[1] == fingerprint
        )

    def is_registered_assessment(
        value: "DeltaVerificationAssessment", fingerprint: str
    ) -> bool:
        entry = assessments.get(id(value))
        if entry is None or entry[0]() is not value or entry[1] != fingerprint:
            return False
        if value._positive_mint_owner != entry[3]:
            return False
        # The witness fingerprint is retained as immutable mint evidence even
        # after the short-lived witness object is released.  The assessment
        # itself carries the endpoint/root/script commitments and is rehashed
        # by ``validate_integrity`` at every projection boundary.
        return bool(entry[2])

    def register_relation(
        value: "DerivationEvidenceRelation", owner: str, fingerprint: str
    ) -> None:
        if _producer_module_from_caller(skip=3) != owner:
            raise TypeError("DELTA_RELATION_REGISTRATION_OWNER_INVALID")
        if type(value) is not DerivationEvidenceRelation:
            raise TypeError("DELTA_RELATION_REGISTRATION_CARRIER_INVALID")
        key = id(value)

        def remove(reference: weakref.ReferenceType["DerivationEvidenceRelation"]) -> None:
            entry = relations.get(key)
            if entry is not None and entry[0] is reference:
                del relations[key]

        relations[key] = (weakref.ref(value, remove), fingerprint, owner)

    def is_registered_relation(
        value: "DerivationEvidenceRelation", fingerprint: str
    ) -> bool:
        entry = relations.get(id(value))
        if entry is None or entry[0]() is not value or entry[1] != fingerprint:
            return False
        if entry[2] not in _DELTA_PRODUCER_MODULES:
            return False
        if type(value) is not DerivationEvidenceRelation:
            return False
        assessment = value.assessment
        return type(assessment) is DeltaVerificationAssessment and is_registered_assessment(
            assessment, assessment._registry_fingerprint()
        )

    return (
        register_witness,
        register_assessment,
        is_registered_witness,
        is_registered_assessment,
        register_relation,
        is_registered_relation,
    )


(
    _register_delta_witness,
    _register_delta_assessment,
    _is_registered_delta_witness,
    _is_registered_delta_assessment,
    _register_delta_relation,
    _is_registered_delta_relation,
) = _make_delta_carrier_registry()


def _require_relation_string(name: str, value: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _require_content_hash(name: str, value: str) -> str:
    """Require the canonical sha256 carrier shape for bounded commitments."""
    _require_relation_string(name, value)
    if len(value) != len("sha256:") + 64 or not value.startswith("sha256:"):
        raise ValueError(f"{name} must be a sha256 content commitment")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise ValueError(f"{name} must be a sha256 content commitment") from exc
    return value


@dataclass(frozen=True, slots=True, weakref_slot=True, init=False, match_args=False)
class DeltaVerificationAssessment:
    """Independent evidence that one exact endpoint delta was checked.

    This is an evidence-plane assessment, not a permit.  ``basis_value_root``
    and ``derived_value_root`` bind the bounded immutable endpoint values; the checker
    identity/profile and operation commitment bind the exact verification
    procedure.  A positive assessment is valid only when the independently
    observed replay root equals the derived endpoint root.  Negative outcomes
    require an explicit residual code/detail so unavailable, ambiguous, and
    mismatched work remains accounted for.
    """

    basis_ref: str
    derived_ref: str
    basis_value_root: str
    derived_value_root: str
    operation_commitment: str
    checker_id: str
    checker_profile: str
    value_root_profile: str
    status: DeltaVerificationStatus
    replayed_value_root: str | None = None
    residual_code: str | None = None
    residual_detail: str | None = None
    assessment_id: str = field(init=False)
    _positive_mint_owner: str | None = field(init=False, repr=False, compare=False)

    def __init__(
        self,
        *,
        basis_ref: str,
        derived_ref: str,
        basis_value_root: str,
        derived_value_root: str,
        operation_commitment: str,
        checker_id: str,
        checker_profile: str,
        value_root_profile: str,
        status: DeltaVerificationStatus,
        replayed_value_root: str | None = None,
        residual_code: str | None = None,
        residual_detail: str | None = None,
    ) -> None:
        for name, value in (
            ("basis_ref", basis_ref),
            ("derived_ref", derived_ref),
            ("basis_value_root", basis_value_root),
            ("derived_value_root", derived_value_root),
            ("operation_commitment", operation_commitment),
            ("checker_id", checker_id),
            ("checker_profile", checker_profile),
            ("value_root_profile", value_root_profile),
            ("status", status),
            ("replayed_value_root", replayed_value_root),
            ("residual_code", residual_code),
            ("residual_detail", residual_detail),
        ):
            object.__setattr__(self, name, value)
        object.__setattr__(self, "_positive_mint_owner", None)
        self._validate_and_set_id(allow_verified=False)

    def _validate_fields(self, *, allow_verified: bool) -> dict[str, JsonValue]:
        for name in (
            "basis_ref",
            "derived_ref",
            "checker_id",
            "checker_profile",
            "value_root_profile",
        ):
            _require_relation_string(name, getattr(self, name))
        _require_content_hash("basis_value_root", self.basis_value_root)
        _require_content_hash("derived_value_root", self.derived_value_root)
        if not isinstance(self.operation_commitment, str) or not self.operation_commitment:
            raise TypeError("operation_commitment must be a non-empty string")
        if not isinstance(self.status, DeltaVerificationStatus):
            raise TypeError("status must be DeltaVerificationStatus")
        if self.status is DeltaVerificationStatus.VERIFIED:
            if not allow_verified:
                raise TypeError(
                    "verified delta assessments must be minted by the checked "
                    "replay factory"
                )
            replayed_value_root = self.replayed_value_root
            if type(replayed_value_root) is not str:
                raise TypeError("verified delta assessment requires a replayed root")
            if replayed_value_root != self.derived_value_root:
                raise ValueError(
                    "verified delta assessment requires replayed_value_root == "
                    "derived_value_root"
                )
            _require_content_hash("operation_commitment", self.operation_commitment)
            _require_content_hash("replayed_value_root", replayed_value_root)
            if self.residual_code is not None or self.residual_detail is not None:
                raise ValueError("verified delta assessment cannot carry a residual")
        else:
            replayed_value_root = self.replayed_value_root
            if replayed_value_root is not None and type(replayed_value_root) is not str:
                raise TypeError("replayed_value_root must be a string or None")
            if replayed_value_root is not None:
                _require_content_hash("replayed_value_root", replayed_value_root)
            if not isinstance(self.residual_code, str) or not self.residual_code:
                raise TypeError("non-verified delta assessment residual_code must be a string")
            if not isinstance(self.residual_detail, str) or not self.residual_detail:
                raise TypeError(
                    "non-verified delta assessment requires residual_code and residual_detail"
                )
        return self._body()

    def _validate_and_set_id(
        self,
        *,
        allow_verified: bool,
        _mint_owner: str | None = None,
    ) -> None:
        if allow_verified:
            if _mint_owner is None:
                raise TypeError(
                    "DELTA_POSITIVE_MINT_OWNER_REQUIRED: verified assessments "
                    "must be minted by their producer seam"
                )
            caller = _producer_module_from_caller(skip=3)
            if caller != _mint_owner:
                raise TypeError(
                    "DELTA_POSITIVE_MINT_OWNER_INVALID: verified assessment "
                    "mint owner does not match its producer"
                )
        body = self._validate_fields(allow_verified=allow_verified)
        object.__setattr__(
            self,
            "assessment_id",
            leaf_hash("delta_verification_assessment", body),
        )

    def validate_integrity(self) -> None:
        """Re-check the body without minting a new assessment id."""

        body = self._validate_fields(allow_verified=True)
        expected = leaf_hash("delta_verification_assessment", body)
        if self.assessment_id != expected:
            raise ValueError("DERIVATION_ASSESSMENT_ID_MISMATCH: assessment body is stale")

    def _body(self) -> dict[str, JsonValue]:
        return {
            "basis_ref": self.basis_ref,
            "derived_ref": self.derived_ref,
            "basis_value_root": self.basis_value_root,
            "derived_value_root": self.derived_value_root,
            "operation_commitment": self.operation_commitment,
            "checker_id": self.checker_id,
            "checker_profile": self.checker_profile,
            "value_root_profile": self.value_root_profile,
            "status": self.status.value,
            "replayed_value_root": self.replayed_value_root,
            "residual_code": self.residual_code,
            "residual_detail": self.residual_detail,
        }

    @property
    def is_verified(self) -> bool:
        """Whether this assessment is the closed positive outcome."""

        return self.status is DeltaVerificationStatus.VERIFIED

    def to_json(self) -> dict[str, JsonValue]:
        # The assessment id is a content commitment, not a one-time
        # constructor check. Re-validate at every projection boundary so an
        # object mutated through Python's escape hatches cannot serialize a
        # stale body as evidence.
        self.validate_integrity()
        if self.is_verified and not _is_registered_delta_assessment(
            self, self._registry_fingerprint()
        ):
            raise TypeError(
                "DERIVATION_ASSESSMENT_UNREGISTERED: verified assessments "
                "must remain linked to a producer-checked witness"
            )
        body = self._body()
        body["assessment_id"] = self.assessment_id
        return body

    def _registry_fingerprint(self) -> str:
        return leaf_hash("delta_assessment_registry", self._body())


@dataclass(frozen=True, slots=True, weakref_slot=True, init=False, match_args=False)
class DeltaVerificationWitness:
    """The typed result of one producer-owned independent replay check.

    Positive assessments consume this carrier rather than a bag of caller
    supplied strings.  Producers construct it only *after* their exact
    endpoint, script-id, replay, and coverage checks have succeeded.  The
    assessment constructor below remains closed to direct positive flags, and
    the witness retains the endpoint/script material needed to re-check the
    commitments before it is consumed into the compact assessment body.
    """

    basis_ref: str
    derived_ref: str
    basis_value_root: str
    derived_value_root: str
    operation_commitment: str
    checker_id: str
    checker_profile: str
    value_root_profile: str
    replayed_value_root: str
    _basis_text: str = field(init=False, repr=False, compare=False)
    _derived_text: str = field(init=False, repr=False, compare=False)
    _replay_ops: tuple[dict[str, JsonValue], ...] = field(
        init=False, repr=False, compare=False
    )
    _replay_owner: str = field(init=False, repr=False, compare=False)

    def __init__(self, **_kwargs: object) -> None:
        raise TypeError(
            "checked delta witnesses can only be minted by the replay-check seam"
        )

    @classmethod
    def _from_checked_replay(
        cls,
        witness: "DeltaVerificationWitness",
    ) -> "DeltaVerificationWitness":
        """Validate a producer-owned witness after independent replay succeeds.

        The seam accepts one exact typed witness only; raw refs/roots/checker
        strings are deliberately not accepted here.  Producer code constructs
        the witness immediately after its independent replay check, then this
        validator and the positive assessment validator re-check its commitments.
        """
        owner = _producer_module_from_caller(skip=2)
        if type(witness) is not cls:
            raise TypeError(
                "checked delta witness seam requires an exact typed witness"
            )
        witness._validate()
        object.__setattr__(witness, "_replay_owner", owner)
        _register_delta_witness(witness, owner, witness._registry_fingerprint())
        return witness

    def _validate(self) -> None:
        for name in (
            "basis_ref",
            "derived_ref",
            "checker_id",
            "checker_profile",
            "value_root_profile",
        ):
            _require_relation_string(name, getattr(self, name))
        for name in (
            "basis_value_root",
            "derived_value_root",
            "operation_commitment",
            "replayed_value_root",
        ):
            _require_content_hash(name, getattr(self, name))
        profile = _DELTA_REPLAY_PROFILES.get(self.checker_profile)
        if profile is None:
            raise ValueError(
                "DERIVATION_CHECKER_PROFILE_UNKNOWN: checked replay profile is "
                "not registered"
            )
        if self.checker_id != profile.checker_id:
            raise ValueError("DERIVATION_CHECKER_ID_MISMATCH: checker id disagrees with profile")
        if self.value_root_profile != profile.value_root_profile:
            raise ValueError(
                "DERIVATION_VALUE_ROOT_PROFILE_MISMATCH: value root profile "
                "disagrees with checker profile"
            )
        basis_text = getattr(self, "_basis_text", None)
        derived_text = getattr(self, "_derived_text", None)
        replay_ops = getattr(self, "_replay_ops", None)
        if type(basis_text) is not str or type(derived_text) is not str:
            raise TypeError(
                "DERIVATION_REPLAY_TEXT_UNAVAILABLE: checked witness must carry "
                "the exact endpoint text used by its replay"
            )
        if type(replay_ops) is not tuple:
            raise TypeError(
                "DERIVATION_REPLAY_OPS_UNAVAILABLE: checked witness must carry "
                "the canonical replay operation tuple"
            )
        replayed: list[str] = []
        copied_bytes = 0
        canonical_ops: list[dict[str, JsonValue]] = []
        for raw_op in replay_ops:
            if type(raw_op) is not dict:
                raise TypeError("DERIVATION_REPLAY_OP_CARRIER_INVALID")
            if set(raw_op) != {"op", "start", "end", "text"}:
                raise ValueError("DERIVATION_REPLAY_OP_KEYS_INVALID")
            op = raw_op["op"]
            start = raw_op["start"]
            end = raw_op["end"]
            text = raw_op["text"]
            if type(op) is not str or type(start) is not int or type(end) is not int:
                raise TypeError("DERIVATION_REPLAY_OP_FIELDS_INVALID")
            if type(text) is not str:
                raise TypeError("DERIVATION_REPLAY_OP_TEXT_INVALID")
            if op == "copy":
                if not 0 <= start <= end <= len(basis_text) or text != "":
                    raise ValueError("DERIVATION_REPLAY_COPY_RANGE_INVALID")
                replayed.append(basis_text[start:end])
                copied_bytes += len(basis_text[start:end].encode("utf-8"))
            elif op == "insert":
                if start != 0 or end != 0:
                    raise ValueError("DERIVATION_REPLAY_INSERT_RANGE_INVALID")
                replayed.append(text)
            else:
                raise ValueError(f"DERIVATION_REPLAY_OP_UNKNOWN: {op!r}")
            canonical_ops.append(
                {"op": op, "start": start, "end": end, "text": text}
            )
        replayed_text = "".join(replayed)
        if replayed_text != derived_text:
            raise ValueError("DERIVATION_REPLAY_MISMATCH: witness replay is not byte-identical")
        target_bytes = len(derived_text.encode("utf-8"))
        coverage = copied_bytes / target_bytes if target_bytes else 1.0
        if coverage < 0.80:
            raise ValueError("DERIVATION_COPY_COVERAGE_BELOW_MINIMUM")
        body = {
            "ops": canonical_ops,
            profile.source_hash_key: leaf_hash(
                profile.text_hash_domain, {"text": basis_text}
            ),
            profile.target_hash_key: leaf_hash(
                profile.text_hash_domain, {"text": derived_text}
            ),
            "copy_coverage": format(coverage, ".17g"),
        }
        if leaf_hash(profile.script_domain, body) != self.operation_commitment:
            raise ValueError("DERIVATION_SCRIPT_ID_MISMATCH: replay operations are stale")
        expected_basis_root = leaf_hash(
            profile.value_root_domain,
            {
                "provision_ref": self.basis_ref,
                "text_hash": leaf_hash(
                    profile.text_hash_domain, {"text": basis_text}
                ),
            },
        )
        expected_derived_root = leaf_hash(
            profile.value_root_domain,
            {
                "provision_ref": self.derived_ref,
                "text_hash": leaf_hash(
                    profile.text_hash_domain, {"text": derived_text}
                ),
            },
        )
        if self.basis_value_root != expected_basis_root:
            raise ValueError("DERIVATION_BASIS_ROOT_MISMATCH: root is not bound to replay text")
        if self.derived_value_root != expected_derived_root:
            raise ValueError("DERIVATION_DERIVED_ROOT_MISMATCH: root is not bound to replay text")
        if self.replayed_value_root != self.derived_value_root:
            raise ValueError(
                "verified delta witness requires replayed_value_root == "
                "derived_value_root"
            )

    def _registry_fingerprint(self) -> str:
        return leaf_hash(
            "delta_witness_registry",
            {
                "basis_ref": self.basis_ref,
                "derived_ref": self.derived_ref,
                "basis_value_root": self.basis_value_root,
                "derived_value_root": self.derived_value_root,
                "operation_commitment": self.operation_commitment,
                "checker_id": self.checker_id,
                "checker_profile": self.checker_profile,
                "value_root_profile": self.value_root_profile,
                "replayed_value_root": self.replayed_value_root,
                "basis_text": self._basis_text,
                "derived_text": self._derived_text,
                "replay_ops": list(self._replay_ops),
                "replay_owner": getattr(self, "_replay_owner", ""),
            },
        )


def _make_verified_delta_assessment(
    witness: DeltaVerificationWitness,
) -> DeltaVerificationAssessment:
    """Mint a positive assessment from a typed checked-replay witness.

    The old raw-string factory was deliberately removed: callers cannot now
    manufacture a positive assessment by passing ``status=VERIFIED`` and
    arbitrary roots/profile strings.  The producer must first hand this seam
    an exact :class:`DeltaVerificationWitness`; negative assessments remain
    publicly constructible so residual accounting is total.
    """

    if type(witness) is not DeltaVerificationWitness:
        raise TypeError(
            "verified delta assessments require an exact checked-replay witness"
        )
    owner = _producer_module_from_caller(skip=2)
    if not _is_registered_delta_witness(witness, witness._registry_fingerprint()):
        raise TypeError(
            "verified delta assessments require a producer-checked witness"
        )
    if getattr(witness, "_replay_owner", None) != owner:
        raise TypeError(
            "verified delta assessments require the witness producer owner"
        )
    assessment = object.__new__(DeltaVerificationAssessment)
    for name, value in (
        ("basis_ref", witness.basis_ref),
        ("derived_ref", witness.derived_ref),
        ("basis_value_root", witness.basis_value_root),
        ("derived_value_root", witness.derived_value_root),
        ("operation_commitment", witness.operation_commitment),
        ("checker_id", witness.checker_id),
        ("checker_profile", witness.checker_profile),
        ("value_root_profile", witness.value_root_profile),
        ("status", DeltaVerificationStatus.VERIFIED),
        ("replayed_value_root", witness.replayed_value_root),
        ("residual_code", None),
        ("residual_detail", None),
    ):
        object.__setattr__(assessment, name, value)
    object.__setattr__(assessment, "_positive_mint_owner", owner)
    assessment._validate_and_set_id(allow_verified=True, _mint_owner=owner)
    _register_delta_assessment(
        assessment,
        owner,
        assessment._registry_fingerprint(),
        witness,
    )
    return assessment

@dataclass(frozen=True, slots=True, weakref_slot=True, init=False, match_args=False)
class DerivationEvidenceRelation:
    """A typed relation between two exact bounded provision-value endpoints.

    The relation is explanatory provenance.  It can only be constructed from
    a positive :class:`DeltaVerificationAssessment`; its evidence-plane edge
    projection deliberately carries no execution permission.
    """

    basis_ref: str
    derived_ref: str
    basis_value_root: str
    derived_value_root: str
    relation_kind: RelationKind
    derivation_kind: str
    operation_commitment: str
    checker_id: str
    checker_profile: str
    assessment: DeltaVerificationAssessment
    assessment_id: str
    relation_id: str = field(init=False)

    def __init__(self, **_kwargs: object) -> None:
        raise TypeError(
            "derivation relations must be built from a checked assessment"
        )

    def _validate_and_set_id(self) -> None:
        for name in (
            "basis_ref",
            "derived_ref",
            "basis_value_root",
            "derived_value_root",
            "derivation_kind",
            "operation_commitment",
            "checker_id",
            "checker_profile",
            "assessment_id",
        ):
            _require_relation_string(name, getattr(self, name))
        if self.derivation_kind != "textual":
            raise ValueError("derivation relation requires textual derivation kind")
        if not isinstance(self.relation_kind, RelationKind):
            raise TypeError("relation_kind must be RelationKind")
        if self.relation_kind is not RelationKind.VERIFIED_TEXTUAL_DERIVATION:
            raise ValueError(
                "derivation relation requires verified_textual_derivation kind"
            )
        if type(self.assessment) is not DeltaVerificationAssessment:
            raise TypeError("assessment must be the exact typed assessment carrier")
        if not _is_registered_delta_assessment(
            self.assessment, self.assessment._registry_fingerprint()
        ):
            raise TypeError(
                "derivation relation requires an assessment minted by its "
                "producer seam"
            )
        if not self.assessment.is_verified:
            raise ValueError("derivation relation requires a verified assessment")
        self.assessment.validate_integrity()
        if self.assessment_id != self.assessment.assessment_id:
            raise ValueError("relation assessment_id does not match assessment body")
        if (
            self.basis_ref != self.assessment.basis_ref
            or self.derived_ref != self.assessment.derived_ref
            or self.basis_value_root != self.assessment.basis_value_root
            or self.derived_value_root != self.assessment.derived_value_root
            or self.operation_commitment != self.assessment.operation_commitment
            or self.checker_id != self.assessment.checker_id
            or self.checker_profile != self.assessment.checker_profile
        ):
            raise ValueError("relation fields disagree with its assessment")
        if leaf_hash("delta_verification_assessment", self.assessment._body()) != self.assessment_id:
            raise ValueError("assessment_id does not match the assessment content hash")
        body = self._body()
        object.__setattr__(
            self,
            "relation_id",
            leaf_hash("derivation_evidence_relation", body),
        )

    def _registry_fingerprint(self) -> str:
        return leaf_hash(
            "delta_relation_registry",
            {
                "basis_ref": self.basis_ref,
                "derived_ref": self.derived_ref,
                "basis_value_root": self.basis_value_root,
                "derived_value_root": self.derived_value_root,
                "relation_kind": self.relation_kind.value,
                "derivation_kind": self.derivation_kind,
                "operation_commitment": self.operation_commitment,
                "checker_id": self.checker_id,
                "checker_profile": self.checker_profile,
                "assessment_id": self.assessment_id,
                "relation_id": self.relation_id,
            },
        )

    def validate_integrity(self) -> None:
        """Re-check the relation and nested assessment without re-minting."""

        for name in (
            "basis_ref",
            "derived_ref",
            "basis_value_root",
            "derived_value_root",
            "derivation_kind",
            "operation_commitment",
            "checker_id",
            "checker_profile",
            "assessment_id",
        ):
            _require_relation_string(name, getattr(self, name))
        if self.derivation_kind != "textual":
            raise ValueError("derivation relation requires textual derivation kind")
        if not isinstance(self.relation_kind, RelationKind):
            raise TypeError("relation_kind must be RelationKind")
        if self.relation_kind is not RelationKind.VERIFIED_TEXTUAL_DERIVATION:
            raise ValueError("derivation relation requires verified_textual_derivation kind")
        if type(self.assessment) is not DeltaVerificationAssessment:
            raise TypeError("assessment must be the exact typed assessment carrier")
        if not _is_registered_delta_assessment(
            self.assessment, self.assessment._registry_fingerprint()
        ):
            raise TypeError(
                "derivation relation requires an assessment minted by its producer seam"
            )
        if not self.assessment.is_verified:
            raise ValueError("derivation relation requires a verified assessment")
        self.assessment.validate_integrity()
        if self.assessment_id != self.assessment.assessment_id:
            raise ValueError("relation assessment_id does not match assessment body")
        if (
            self.basis_ref != self.assessment.basis_ref
            or self.derived_ref != self.assessment.derived_ref
            or self.basis_value_root != self.assessment.basis_value_root
            or self.derived_value_root != self.assessment.derived_value_root
            or self.operation_commitment != self.assessment.operation_commitment
            or self.checker_id != self.assessment.checker_id
            or self.checker_profile != self.assessment.checker_profile
        ):
            raise ValueError("relation fields disagree with its assessment")
        if leaf_hash("delta_verification_assessment", self.assessment._body()) != self.assessment_id:
            raise ValueError("assessment_id does not match the assessment content hash")
        if not _is_registered_delta_relation(self, self._registry_fingerprint()):
            raise TypeError(
                "DERIVATION_RELATION_UNREGISTERED: relation must remain the exact "
                "producer-registered carrier"
            )
        expected = leaf_hash("derivation_evidence_relation", self._body())
        if self.relation_id != expected:
            raise ValueError("DERIVATION_RELATION_ID_MISMATCH: relation body is stale")

    @classmethod
    def from_assessment(
        cls,
        assessment: DeltaVerificationAssessment,
        *,
        relation_kind: RelationKind,
        derivation_kind: str,
    ) -> "DerivationEvidenceRelation":
        """Construct a relation only from a matching positive assessment."""

        if type(assessment) is not DeltaVerificationAssessment:
            raise TypeError(
                "DERIVATION_RELATION_REQUIRES_TYPED_ASSESSMENT: assessment must "
                "be the exact DeltaVerificationAssessment carrier"
            )
        if not assessment.is_verified:
            raise ValueError(
                "DERIVATION_RELATION_REQUIRES_VERIFIED_ASSESSMENT: "
                "a non-positive delta assessment cannot emit a relation"
            )
        if not _is_registered_delta_assessment(
            assessment, assessment._registry_fingerprint()
        ):
            raise TypeError(
                "DERIVATION_RELATION_REQUIRES_PRODUCER_ASSESSMENT: assessment "
                "was not minted by a registered producer seam"
            )
        assessment.validate_integrity()
        relation = object.__new__(cls)
        for name, value in (
            ("basis_ref", assessment.basis_ref),
            ("derived_ref", assessment.derived_ref),
            ("basis_value_root", assessment.basis_value_root),
            ("derived_value_root", assessment.derived_value_root),
            ("relation_kind", relation_kind),
            ("derivation_kind", derivation_kind),
            ("operation_commitment", assessment.operation_commitment),
            ("checker_id", assessment.checker_id),
            ("checker_profile", assessment.checker_profile),
            ("assessment", assessment),
            ("assessment_id", assessment.assessment_id),
        ):
            object.__setattr__(relation, name, value)
        relation._validate_and_set_id()
        owner = _producer_module_from_caller(skip=2)
        _register_delta_relation(
            relation, owner, relation._registry_fingerprint()
        )
        return relation

    def _body(self) -> dict[str, JsonValue]:
        return {
            "basis_ref": self.basis_ref,
            "derived_ref": self.derived_ref,
            "basis_value_root": self.basis_value_root,
            "derived_value_root": self.derived_value_root,
            "relation_kind": self.relation_kind.value,
            "derivation_kind": self.derivation_kind,
            "operation_commitment": self.operation_commitment,
            "checker_id": self.checker_id,
            "checker_profile": self.checker_profile,
            "assessment": self.assessment.to_json(),
            "assessment_id": self.assessment_id,
        }

    def to_json(self) -> dict[str, JsonValue]:
        self.validate_integrity()
        body = self._body()
        body["relation_id"] = self.relation_id
        return body

    def to_edge_body(
        self,
        *,
        corpus_version: str,
        branch_id: str = "actual",
        policy_id: str = "",
    ) -> dict[str, JsonValue]:
        """Project the relation into the generic evidence-plane edge algebra."""

        self.validate_integrity()

        return build_relation_edge(
            relation_kind=self.relation_kind,
            source_ref=self.derived_ref,
            target_set=(self.basis_ref,),
            target_set_semantics=TargetSetSemantics.SINGLE,
            authority_plane=AuthorityPlane.EVIDENCE,
            verification_level=VerificationLevel.DELTA_VERIFIED,
            effect_execution_authorization=False,
            edge_status=EdgeStatus.RESOLVED,
            effective_scope={
                "branch_id": branch_id,
                "policy_id": policy_id,
                "derivation_kind": self.derivation_kind,
                "basis_value_root": self.basis_value_root,
                "derived_value_root": self.derived_value_root,
                "root_profile": self.assessment.value_root_profile,
                "operation_commitment": self.operation_commitment,
                "checker_id": self.checker_id,
                "checker_profile": self.checker_profile,
                "assessment_id": self.assessment_id,
                "assessment": self.assessment.to_json(),
                "relation_id": self.relation_id,
                "means": "independently_checked_derivation_relation",
                "does_not_imply": ["mutation_permission", "legal_lineage"],
            },
            corpus_version=corpus_version,
            branch_id=branch_id,
            policy_id=policy_id,
            evidence_refs=(self.assessment_id, self.operation_commitment),
        )


# --------------------------------------------------------------------------- #
# The legality matrix (§25.3) — the teeth. A PURE function over the body.      #
# --------------------------------------------------------------------------- #

# legal_state ⇒ verification_level ∈ this set ∧ effect_execution_authorization=true,
# except that verified_textual_derivation is deliberately evidence-only.  The
# bounded derivation tranche proves a relation between immutable endpoint values;
# it does not grant replay permission or operative-law authority.
_LEGAL_STATE_ALLOWED_VERIFICATION: frozenset[str] = frozenset(
    {
        VerificationLevel.HASH_IDENTITY.value,
        VerificationLevel.REPLAY_VERIFIED.value,
        VerificationLevel.DELTA_VERIFIED.value,
        VerificationLevel.DATE_COMPUTABLE.value,
        VerificationLevel.REGISTRY_RESOLVED.value,
    }
)

# {induced_similarity, external_assessment, source_asserted, unverified} ⇒
# authority_plane ∈ {surface, evidence, overlay} ∧ effect_execution_authorization=false.
_WEAK_VERIFICATION: frozenset[str] = frozenset(
    {
        VerificationLevel.INDUCED_SIMILARITY.value,
        VerificationLevel.EXTERNAL_ASSESSMENT.value,
        VerificationLevel.SOURCE_ASSERTED.value,
        VerificationLevel.UNVERIFIED.value,
    }
)
_WEAK_ALLOWED_PLANES: frozenset[str] = frozenset(
    {
        AuthorityPlane.SURFACE.value,
        AuthorityPlane.EVIDENCE.value,
        AuthorityPlane.OVERLAY.value,
    }
)


def edge_authority_violation(body: dict[str, JsonValue]) -> str | None:
    """Return a reason string iff the edge body is an ILLEGAL authority×evidence
    combination (§25.3), else ``None``. PURE — no I/O, no hashing.

    Two rules, exactly as the design freezes them:

    1. ``authority_plane == legal_state`` REQUIRES ``verification_level`` in
       ``{hash_identity, replay_verified, delta_verified, date_computable,
       registry_resolved}`` AND ``effect_execution_authorization is True``. (A kinship /
       induced edge masquerading as legal_state must fail.)
    2. ``verification_level`` in ``{induced_similarity, external_assessment,
       source_asserted, unverified}`` REQUIRES ``authority_plane`` in
       ``{surface, evidence, overlay}`` AND ``effect_execution_authorization is False``.

    The two rules together also forbid the cross-combination (e.g.
    ``source_asserted`` + ``legal_state``: rule 1 bars it because the level is
    not in the allowed set; rule 2 bars it because the plane is not weak-allowed
    — both fire, and we report the most specific first).
    """
    plane = body.get("authority_plane")
    level = body.get("verification_level")
    replay = body.get("effect_execution_authorization")
    relation_kind = body.get("relation_kind")

    # A checked textual delta is still provenance evidence.  Its replay check
    # authorizes the *assessment* only; it can never promote the relation into
    # legal-state or carry an execution permit.  Keep this rule in the shared
    # algebra so a generic caller cannot bypass the producer-side assertion.
    if relation_kind == RelationKind.VERIFIED_TEXTUAL_DERIVATION.value:
        if plane != AuthorityPlane.EVIDENCE.value:
            return (
                "verified_textual_derivation is evidence-only and forbids "
                f"authority_plane={plane!r}"
            )
        if level != VerificationLevel.DELTA_VERIFIED.value:
            return (
                "verified_textual_derivation requires "
                f"verification_level={VerificationLevel.DELTA_VERIFIED.value!r} "
                f"(got {level!r})"
            )
        if replay is not False:
            return (
                "verified_textual_derivation requires "
                "effect_execution_authorization=false "
                f"(got {replay!r})"
            )

    # Rule 1 — legal_state demands a strong evidence class + replay authority.
    if plane == AuthorityPlane.LEGAL_STATE.value:
        if level not in _LEGAL_STATE_ALLOWED_VERIFICATION:
            return (
                f"authority_plane=legal_state forbids verification_level={level!r} "
                f"(legal_state requires one of "
                f"{sorted(_LEGAL_STATE_ALLOWED_VERIFICATION)})"
            )
        if replay is not True:
            return (
                "authority_plane=legal_state requires effect_execution_authorization=true "
                f"(got effect_execution_authorization={replay!r})"
            )

    # Rule 2 — a weak evidence class is barred from any strong plane and from
    # claiming replay authority.
    if level in _WEAK_VERIFICATION:
        if plane not in _WEAK_ALLOWED_PLANES:
            return (
                f"verification_level={level!r} forbids authority_plane={plane!r} "
                f"(weak evidence requires one of {sorted(_WEAK_ALLOWED_PLANES)})"
            )
        if replay is not False:
            return (
                f"verification_level={level!r} requires effect_execution_authorization=false "
                f"(got effect_execution_authorization={replay!r})"
            )

    return None


# --------------------------------------------------------------------------- #
# The builder.                                                                  #
# --------------------------------------------------------------------------- #


def build_relation_edge(
    *,
    relation_kind: RelationKind,
    source_ref: str,
    target_set: tuple[str, ...],
    target_set_semantics: TargetSetSemantics,
    authority_plane: AuthorityPlane,
    verification_level: VerificationLevel,
    effect_execution_authorization: bool,
    edge_status: EdgeStatus,
    effective_scope: dict[str, JsonValue],
    corpus_version: str,
    branch_id: str = "actual",
    policy_id: str = "",
    evidence_refs: tuple[str, ...] = (),
    residual_refs: tuple[str, ...] = (),
    finding_refs: tuple[str, ...] = (),
) -> dict[str, JsonValue]:
    """Build ONE ``lawvm.legal_relation_edge.v0`` body dict (§25.1).

    The returned body is a canonical-JSON object carrying a content-addressed
    ``edge_id = LeafHash("legal_relation_edge", body_without_edge_id)`` — the id
    is computed over the body WITHOUT itself (§1.3), exactly as
    ``content_leaf_hash`` / ``resolution_id`` are. Enums are stored as their
    string ``.value`` so the body is plain JSON; ``target_set`` and the
    ``*_refs`` are sorted into deterministic order (the ``target_set`` is a SET
    by name — §25.1 — so the same logical edge yields a byte-identical
    ``edge_id`` regardless of caller order).

    The builder does NOT itself reject an illegal authority×evidence combination
    — a caller may legitimately construct one for a fire-drill / test fixture.
    Legality is enforced by :func:`edge_authority_violation` and, in production,
    by the checker's ``_check_relation_edge_authority`` L-check.
    """
    body: dict[str, JsonValue] = {
        "schema": SCHEMA_RELATION_EDGE,
        "relation_kind": relation_kind.value,
        "source_ref": source_ref,
        "target_set": sorted(target_set),
        "target_set_semantics": target_set_semantics.value,
        "authority_plane": authority_plane.value,
        "verification_level": verification_level.value,
        "effect_execution_authorization": bool(effect_execution_authorization),
        "edge_status": edge_status.value,
        "effective_scope": dict(effective_scope),
        "corpus_version": corpus_version,
        "branch_id": branch_id,
        "policy_id": policy_id,
        "evidence_refs": sorted(evidence_refs),
        "residual_refs": sorted(residual_refs),
        "finding_refs": sorted(finding_refs),
    }
    body["edge_id"] = leaf_hash(_DOMAIN_RELATION_EDGE, body)
    return body


def recompute_edge_id(body: dict[str, JsonValue]) -> str:
    """Recompute ``edge_id`` from ``body`` WITHOUT its own ``edge_id`` (§1.3).

    The checker uses this to verify text/identity integrity of an edge row: the
    declared ``edge_id`` must equal ``LeafHash("legal_relation_edge", body \\
    {edge_id})``. Kept here so the preimage convention lives with the builder
    and the two cannot drift.
    """
    without_id = {key: value for key, value in body.items() if key != "edge_id"}
    return leaf_hash(_DOMAIN_RELATION_EDGE, without_id)
