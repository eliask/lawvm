"""Classify observation deltas vs supplied predecessor fingerprints.

Consumes genesis members and request-bound predecessor observation rows
(``base_ir`` locus / ``TimelineBaseSeedAccount`` seed rows). Never calls
timeline builders, PIT, oracle, chapter seed, or replay.
"""

from lawvm.finland.enactment_genesis.account import (
    GenesisMemberRow,
    GenesisMemberTerminal,
    PredecessorDeltaClass,
    PredecessorDeltaRow,
    delta_root_for,
)
from lawvm.finland.enactment_genesis.request import (
    FinlandEnactmentGenesisRequest,
    PredecessorObservationRow,
)
from lawvm.substrate.roots import leaf_hash


def member_observation_fingerprint(member: GenesisMemberRow) -> str:
    """Stable observation fingerprint for matching predecessor loci/seed rows."""
    return leaf_hash(
        "fi.enactment_genesis.member_observation_fingerprint",
        {
            "role": str(member.role),
            "compartment": str(member.compartment),
            "content_digest": member.content_digest,
            "revision_id": member.revision_id,
            "selected_use_root": member.selected_use_root,
        },
    )


def classify_predecessor_deltas(
    request: FinlandEnactmentGenesisRequest,
    members: tuple[GenesisMemberRow, ...],
) -> tuple[PredecessorDeltaRow, ...]:
    """Classify every supplied predecessor observation against compiled members.

    Classes: match / topology_only / normalization / frontier / unexplained.
    Unexplained rows are returned; callers withhold Produced when any exist.
    """
    compiled = tuple(
        member
        for member in members
        if member.terminal is GenesisMemberTerminal.COMPILED_GENESIS_OCCURRENCE
    )
    fingerprint_to_member: dict[str, GenesisMemberRow] = {
        member_observation_fingerprint(member): member for member in compiled
    }
    # Content-digest index for topology/normalization near-matches.
    digest_to_members: dict[str, list[GenesisMemberRow]] = {}
    for member in compiled:
        digest_to_members.setdefault(member.content_digest, []).append(member)

    rows: list[PredecessorDeltaRow] = []
    for observation in request.predecessor_observations:
        rows.append(
            _classify_one(
                observation=observation,
                fingerprint_to_member=fingerprint_to_member,
                digest_to_members=digest_to_members,
            )
        )
    return tuple(rows)


def _classify_one(
    *,
    observation: PredecessorObservationRow,
    fingerprint_to_member: dict[str, GenesisMemberRow],
    digest_to_members: dict[str, list[GenesisMemberRow]],
) -> PredecessorDeltaRow:
    if observation.frontier_marker:
        delta_class = PredecessorDeltaClass.FRONTIER
        matched = None
    elif observation.fingerprint in fingerprint_to_member:
        matched_member = fingerprint_to_member[observation.fingerprint]
        matched = matched_member.member_id
        if observation.topology_marker:
            delta_class = PredecessorDeltaClass.TOPOLOGY_ONLY
        elif observation.normalization_marker:
            delta_class = PredecessorDeltaClass.NORMALIZATION
        else:
            delta_class = PredecessorDeltaClass.MATCH
    elif observation.topology_marker and _digest_hit(
        observation, digest_to_members
    ):
        matched = digest_to_members[
            _extract_digest_hint(observation)
        ][0].member_id
        delta_class = PredecessorDeltaClass.TOPOLOGY_ONLY
    elif observation.normalization_marker and _digest_hit(
        observation, digest_to_members
    ):
        matched = digest_to_members[
            _extract_digest_hint(observation)
        ][0].member_id
        delta_class = PredecessorDeltaClass.NORMALIZATION
    else:
        matched = None
        delta_class = PredecessorDeltaClass.UNEXPLAINED

    return PredecessorDeltaRow(
        observation_id=observation.observation_id,
        fingerprint=observation.fingerprint,
        delta_class=delta_class,
        matched_member_id=matched,
        delta_root=delta_root_for(
            observation_id=observation.observation_id,
            fingerprint=observation.fingerprint,
            delta_class=delta_class,
            matched_member_id=matched,
        ),
    )


def _extract_digest_hint(observation: PredecessorObservationRow) -> str:
    marker = observation.topology_marker or observation.normalization_marker or ""
    if marker.startswith("digest:"):
        return marker.removeprefix("digest:")
    return ""


def _digest_hit(
    observation: PredecessorObservationRow,
    digest_to_members: dict[str, list[GenesisMemberRow]],
) -> bool:
    hint = _extract_digest_hint(observation)
    return bool(hint) and hint in digest_to_members
