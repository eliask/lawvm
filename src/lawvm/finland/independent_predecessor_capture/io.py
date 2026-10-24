"""Load and store banked independent predecessor capture artifacts."""

import json
from pathlib import Path

from lawvm.finland.independent_predecessor_capture.carriers import (
    IndependentPredecessorCapture,
)
from lawvm.finland.independent_predecessor_capture.constants import (
    CAPTURE_PROFILE_ID,
)
from lawvm.finland.independent_predecessor_capture.project import (
    capture_from_jsonable,
    capture_to_jsonable,
    encode_capture_json,
)
from lawvm.finland.independent_predecessor_capture.validate import (
    assert_valid_capture,
)
from lawvm.substrate.canonical_json import JsonValue

BANKED_DIR = Path(__file__).resolve().parent / "banked"


def banked_filename(work_id: str, *, profile: str = CAPTURE_PROFILE_ID) -> str:
    safe = work_id.replace("/", "_")
    return f"{safe}.{profile}.json"


def banked_path(work_id: str, *, profile: str = CAPTURE_PROFILE_ID) -> Path:
    return BANKED_DIR / banked_filename(work_id, profile=profile)


def write_capture(
    capture: IndependentPredecessorCapture,
    path: Path | None = None,
    *,
    validate: bool = True,
) -> Path:
    if validate:
        assert_valid_capture(capture)
    target = path if path is not None else banked_path(capture.work_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Persist the same canonical bytes used for hashing, plus a trailing
    # newline for ordinary text-tool friendliness. The trailing newline is
    # not part of the artifact_digest preimage (digest is over carriers).
    target.write_bytes(encode_capture_json(capture) + b"\n")
    return target


def read_capture(
    path: Path,
    *,
    validate: bool = True,
) -> IndependentPredecessorCapture:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"capture file must be a JSON object: {path}")
    capture = capture_from_jsonable(raw)
    if validate:
        assert_valid_capture(capture)
    return capture


def read_banked_capture(
    work_id: str,
    *,
    validate: bool = True,
) -> IndependentPredecessorCapture:
    return read_capture(banked_path(work_id), validate=validate)


def capture_as_jsonable(
    capture: IndependentPredecessorCapture,
) -> dict[str, JsonValue]:
    return capture_to_jsonable(capture)
