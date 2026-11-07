"""Shared test support for the LawVM API package (not collected as a test module)."""

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
import hashlib
from pathlib import Path
from collections.abc import Generator
from typing import Any

FIXTURE_CATALOG_SCHEMA = "lawvm.test_fixture_catalog.v1"
SYNTHETIC_CONTENT_HASH = "ff93182c91b2eb47547476aaf4bcef8f79ba7709a6ef14c2ca0b56f380e9333d"


class FixtureCatalogError(ValueError):
    """The declared test fixture catalog is malformed or inconsistent."""


class FixtureResolutionStatus(StrEnum):
    """A declared fixture's content-accounting outcome."""

    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    MISMATCH = "mismatch"


def _fixture_text(name: str, value: object) -> str:
    if type(value) is not str or not value.strip():
        raise FixtureCatalogError(f"{name} must be non-empty text")
    return value


def _fixture_sha256(name: str, value: object) -> str:
    digest = _fixture_text(name, value)
    if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
        raise FixtureCatalogError(f"{name} must be a lowercase SHA-256 digest")
    return digest


def _reject_duplicate_fixture_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise FixtureCatalogError(f"duplicate fixture-catalog key: {key!r}")
        result[key] = value
    return result


def _fixture_manifest_root(entries: tuple["FixtureSpec", ...]) -> str:
    payload = json.dumps(
        [entry.to_wire() for entry in entries],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True, slots=True)
class FixtureSpec:
    """One explicit, repository-relative test fixture declaration."""

    fixture_id: str
    purpose: str
    relative_path: str
    sha256: str
    byte_length: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "fixture_id", _fixture_text("fixture_id", self.fixture_id))
        object.__setattr__(self, "purpose", _fixture_text("purpose", self.purpose))
        relative_path = _fixture_text("relative_path", self.relative_path)
        if "\\" in relative_path:
            raise FixtureCatalogError("relative_path must use forward slashes")
        path = Path(relative_path)
        if path.is_absolute() or ".." in path.parts or not path.parts:
            raise FixtureCatalogError(f"relative_path must stay below the catalog root: {relative_path!r}")
        object.__setattr__(self, "relative_path", relative_path)
        object.__setattr__(self, "sha256", _fixture_sha256("sha256", self.sha256))
        if type(self.byte_length) is not int or self.byte_length < 0:
            raise FixtureCatalogError("byte_length must be a non-negative integer")

    def to_wire(self) -> dict[str, object]:
        return {
            "fixture_id": self.fixture_id,
            "purpose": self.purpose,
            "relative_path": self.relative_path,
            "sha256": self.sha256,
            "byte_length": self.byte_length,
        }


@dataclass(frozen=True, slots=True)
class FixtureResolution:
    """The non-authoritative result of checking one declared fixture."""

    fixture_id: str
    status: FixtureResolutionStatus
    path: Path | None
    expected_sha256: str | None
    actual_sha256: str | None
    expected_length: int | None
    actual_length: int | None
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "fixture_id", _fixture_text("fixture_id", self.fixture_id))
        if type(self.status) is not FixtureResolutionStatus:
            raise TypeError("status must be FixtureResolutionStatus")
        if self.path is not None and not isinstance(self.path, Path):
            raise TypeError("path must be Path or None")
        if type(self.reason) is not str or not self.reason.strip():
            raise FixtureCatalogError("reason must be non-empty text")
        for name in ("expected_sha256", "actual_sha256"):
            value = getattr(self, name)
            if value is not None:
                _fixture_sha256(name, value)
        for name in ("expected_length", "actual_length"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 0):
                raise FixtureCatalogError(f"{name} must be a non-negative integer or None")

    @property
    def available(self) -> bool:
        return self.status is FixtureResolutionStatus.AVAILABLE


@dataclass(frozen=True, slots=True)
class FixtureCatalog:
    """An explicit test-only catalog; it never scans ambient directories."""

    root: Path
    catalog_id: str
    entries: tuple[FixtureSpec, ...]
    entry_manifest_root: str
    schema: str = FIXTURE_CATALOG_SCHEMA

    def __post_init__(self) -> None:
        if not isinstance(self.root, Path):
            raise TypeError("root must be Path")
        object.__setattr__(self, "catalog_id", _fixture_text("catalog_id", self.catalog_id))
        if self.schema != FIXTURE_CATALOG_SCHEMA:
            raise FixtureCatalogError(f"unsupported fixture catalog schema: {self.schema!r}")
        if type(self.entries) is not tuple or not all(type(entry) is FixtureSpec for entry in self.entries):
            raise TypeError("entries must be a tuple of FixtureSpec values")
        ids = [entry.fixture_id for entry in self.entries]
        paths = [entry.relative_path for entry in self.entries]
        if len(ids) != len(set(ids)):
            raise FixtureCatalogError("fixture catalog contains duplicate fixture_id values")
        if len(paths) != len(set(paths)):
            raise FixtureCatalogError("fixture catalog contains duplicate relative_path values")
        expected_root = _fixture_manifest_root(tuple(sorted(self.entries, key=lambda entry: entry.fixture_id)))
        if self.entry_manifest_root != expected_root:
            raise FixtureCatalogError("fixture catalog entry_manifest_root does not match entries")

    @classmethod
    def from_entries(
        cls,
        root: Path,
        *,
        catalog_id: str,
        entries: tuple[FixtureSpec, ...],
    ) -> "FixtureCatalog":
        """Build an explicit catalog for a temporary, test-owned root."""

        if not isinstance(root, Path):
            raise TypeError("root must be Path")
        normalized = tuple(sorted(entries, key=lambda entry: entry.fixture_id))
        return cls(
            root=root.resolve(strict=True),
            catalog_id=catalog_id,
            entries=normalized,
            entry_manifest_root=_fixture_manifest_root(normalized),
        )

    @classmethod
    def from_file(cls, manifest_path: Path, *, root: Path) -> "FixtureCatalog":
        if not isinstance(manifest_path, Path) or not isinstance(root, Path):
            raise TypeError("manifest_path and root must be Path")
        try:
            root_resolved = root.resolve(strict=True)
            raw = manifest_path.read_bytes()
        except OSError as exc:
            raise FixtureCatalogError(f"fixture catalog is unavailable: {manifest_path}") from exc
        try:
            decoded = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_fixture_keys)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FixtureCatalogError("fixture catalog is not valid UTF-8 JSON") from exc
        if type(decoded) is not dict:
            raise FixtureCatalogError("fixture catalog must be a JSON object")
        expected_keys = {"schema", "catalog_id", "entry_manifest_root", "entries"}
        if set(decoded) != expected_keys:
            raise FixtureCatalogError("fixture catalog fields do not match schema")
        entries_raw = decoded["entries"]
        if type(entries_raw) is not list:
            raise FixtureCatalogError("fixture catalog entries must be a list")
        entries: list[FixtureSpec] = []
        for row in entries_raw:
            if type(row) is not dict or set(row) != {
                "fixture_id", "purpose", "relative_path", "sha256", "byte_length"
            }:
                raise FixtureCatalogError("fixture catalog entry has the wrong shape")
            entries.append(
                FixtureSpec(
                    fixture_id=row["fixture_id"],
                    purpose=row["purpose"],
                    relative_path=row["relative_path"],
                    sha256=row["sha256"],
                    byte_length=row["byte_length"],
                )
            )
        try:
            catalog = cls(
                root=root_resolved,
                catalog_id=_fixture_text("catalog_id", decoded["catalog_id"]),
                entries=tuple(sorted(entries, key=lambda entry: entry.fixture_id)),
                entry_manifest_root=_fixture_sha256("entry_manifest_root", decoded["entry_manifest_root"]),
                schema=_fixture_text("schema", decoded["schema"]),
            )
        except (TypeError, ValueError) as exc:
            if isinstance(exc, FixtureCatalogError):
                raise
            raise FixtureCatalogError("fixture catalog contains invalid fields") from exc
        return catalog

    def resolve(self, fixture_id: str) -> FixtureResolution:
        fixture_id = _fixture_text("fixture_id", fixture_id)
        spec = next((entry for entry in self.entries if entry.fixture_id == fixture_id), None)
        if spec is None:
            return FixtureResolution(
                fixture_id=fixture_id,
                status=FixtureResolutionStatus.UNAVAILABLE,
                path=None,
                expected_sha256=None,
                actual_sha256=None,
                expected_length=None,
                actual_length=None,
                reason="FIXTURE_ID_NOT_DECLARED",
            )
        candidate = self.root / spec.relative_path
        try:
            resolved = candidate.resolve(strict=False)
            resolved.relative_to(self.root)
        except (OSError, ValueError):
            return FixtureResolution(
                fixture_id=fixture_id,
                status=FixtureResolutionStatus.MISMATCH,
                path=None,
                expected_sha256=spec.sha256,
                actual_sha256=None,
                expected_length=spec.byte_length,
                actual_length=None,
                reason="FIXTURE_PATH_ESCAPES_ROOT",
            )
        if not resolved.exists():
            return FixtureResolution(
                fixture_id=fixture_id,
                status=FixtureResolutionStatus.UNAVAILABLE,
                path=resolved,
                expected_sha256=spec.sha256,
                actual_sha256=None,
                expected_length=spec.byte_length,
                actual_length=None,
                reason="FIXTURE_CONTENT_UNAVAILABLE",
            )
        if not resolved.is_file():
            return FixtureResolution(
                fixture_id=fixture_id,
                status=FixtureResolutionStatus.MISMATCH,
                path=resolved,
                expected_sha256=spec.sha256,
                actual_sha256=None,
                expected_length=spec.byte_length,
                actual_length=None,
                reason="FIXTURE_PATH_NOT_REGULAR_FILE",
            )
        try:
            payload = resolved.read_bytes()
        except OSError:
            return FixtureResolution(
                fixture_id=fixture_id,
                status=FixtureResolutionStatus.UNAVAILABLE,
                path=resolved,
                expected_sha256=spec.sha256,
                actual_sha256=None,
                expected_length=spec.byte_length,
                actual_length=None,
                reason="FIXTURE_CONTENT_UNAVAILABLE",
            )
        actual_sha256 = hashlib.sha256(payload).hexdigest()
        actual_length = len(payload)
        status = (
            FixtureResolutionStatus.AVAILABLE
            if actual_sha256 == spec.sha256 and actual_length == spec.byte_length
            else FixtureResolutionStatus.MISMATCH
        )
        return FixtureResolution(
            fixture_id=fixture_id,
            status=status,
            path=resolved,
            expected_sha256=spec.sha256,
            actual_sha256=actual_sha256,
            expected_length=spec.byte_length,
            actual_length=actual_length,
            reason="FIXTURE_CONTENT_MATCH" if status is FixtureResolutionStatus.AVAILABLE else "FIXTURE_CONTENT_MISMATCH",
        )


@contextmanager
def serve_app(app: Any) -> Generator[str]:
    """Run a FastAPI app on an ephemeral port in a background thread.

    Yields the ``http://127.0.0.1:<port>`` base URL. The SDK parity tests need
    a real HTTP server (httpx's ``ASGITransport`` is async-only and this SDK is
    sync).
    """
    import uvicorn

    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 30
        while not server.started:
            if time.time() > deadline:
                raise RuntimeError("uvicorn did not start")
            time.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=30)


def make_synthetic_transition_db(
    path: Path,
    *,
    statute_id: str = "9/2023",
    jurisdiction: str = "fi",
) -> None:
    """Build a minimal transition-graph.v1 SQLite export for reader tests."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE meta (
            key   TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE TABLE transitions (
            transition_id   TEXT PRIMARY KEY,
            sequence        INTEGER,
            effective_date  TEXT,
            expires_date    TEXT,
            action          TEXT,
            target_address  TEXT,
            pre_hash        TEXT,
            post_hash       TEXT,
            payload_hash    TEXT,
            legal_op_kind   TEXT,
            legal_op_summary TEXT,
            source_id       TEXT,
            he_ref          TEXT,
            source_ref      TEXT,
            flags           TEXT
        );
        CREATE TABLE active_at (
            date         TEXT,
            address      TEXT,
            content_hash TEXT,
            transition_id TEXT,
            PRIMARY KEY (date, address)
        );
        CREATE TABLE checkpoints (
            date             TEXT PRIMARY KEY,
            address_prefix   TEXT,
            tree_hash        TEXT,
            active_node_count INTEGER
        );
        CREATE TABLE source_artifacts (
            source_id    TEXT PRIMARY KEY,
            kind         TEXT,
            canonical_id TEXT,
            title        TEXT,
            url          TEXT,
            content_hash TEXT,
            date         TEXT
        );
        CREATE TABLE display_nodes (
            date    TEXT,
            address TEXT,
            kind    TEXT,
            label   TEXT,
            num     TEXT,
            heading TEXT,
            PRIMARY KEY (date, address)
        );
        CREATE TABLE content_blobs (
            content_hash TEXT PRIMARY KEY,
            content_json BLOB
        );
        """
    )
    meta_rows = {
        "statute_id": statute_id,
        "title": "Luonnonsuojelulaki",
        "jurisdiction": jurisdiction,
        "lang": "fi",
        "schema_version": "transition-graph.v1",
        "change_dates": ["2023-06-01", "2024-01-01"],
    }
    for key, value in meta_rows.items():
        con.execute("INSERT INTO meta VALUES (?, ?)", (key, json.dumps(value)))
    transitions = [
        (
            "t1",
            1,
            "2023-06-01",
            None,
            "set_subtree",
            "section:1",
            "h0",
            "h1",
            None,
            "insert",
            "insert",
            "",
            "",
            "",
            None,
        ),
        (
            "t2",
            2,
            "2024-01-01",
            None,
            "set_subtree",
            "section:1",
            "h1",
            "h2",
            None,
            "amend",
            "amend",
            "100/2024",
            "",
            "HE 42/2023 vp",
            None,
        ),
        (
            "t3",
            3,
            "2024-01-01",
            None,
            "set_subtree",
            "section:2",
            "h0",
            "h2",
            None,
            "insert",
            "insert",
            "100/2024",
            "",
            "HE 42/2023 vp",
            None,
        ),
    ]
    for row in transitions:
        con.execute("INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
    active_at = [
        ("2023-06-01", "section:1", "HASH1", "t1"),
        ("2024-01-01", "section:1", SYNTHETIC_CONTENT_HASH, "t2"),
        ("2024-01-01", "section:2", SYNTHETIC_CONTENT_HASH, "t3"),
    ]
    for date, address, content_hash, transition_id in active_at:
        con.execute("INSERT INTO active_at VALUES (?,?,?,?)", (date, address, content_hash, transition_id))
    checkpoints = [
        ("2023-06-01", "", "root1", 1),
        ("2024-01-01", "", "root2", 2),
    ]
    for date, prefix, tree_hash, count in checkpoints:
        con.execute("INSERT INTO checkpoints VALUES (?,?,?,?)", (date, prefix, tree_hash, count))
    source_artifacts = [
        ("9/2023", "statute", "9/2023", "Luonnonsuojelulaki", "https://www.finlex.fi/fi/lainsaadanto/2023/9", None, ""),
        (
            "100/2024",
            "amendment",
            "100/2024",
            "Laki luonnonsuojelulain muuttamisesta",
            "https://www.finlex.fi/fi/lainsaadanto/saadoskokoelma/2024/100",
            None,
            "2024-06-01",
        ),
    ]
    for row in source_artifacts:
        con.execute("INSERT INTO source_artifacts VALUES (?,?,?,?,?,?,?)", row)
    display_nodes = [
        ("2023-06-01", "section:1", "section", "1", "1 §", "Soveltamisala"),
        ("2023-06-01", "section:2", "section", "2", "2 §", "Määritelmät"),
        ("2024-01-01", "section:1", "section", "1", "1 §", "Soveltamisala"),
        ("2024-01-01", "section:2", "section", "2", "2 §", "Määritelmät"),
    ]
    for row in display_nodes:
        con.execute("INSERT INTO display_nodes VALUES (?,?,?,?,?,?)", row)
    blob_text = {
        "text": "Tämän lain tarkoituksena on metsien hyvän terveydentilan ylläpitäminen ja metsätuhojen torjuminen.",
        "attrs": {},
        "children": [],
        "kind": "content",
        "label": None,
    }
    con.execute(
        "INSERT INTO content_blobs VALUES (?, ?)", (SYNTHETIC_CONTENT_HASH, json.dumps(blob_text, ensure_ascii=False).encode("utf-8"))
    )
    con.commit()
    con.close()


def make_synthetic_family_db(
    path: Path,
    *,
    family_id: str = "fi:test-family",
    schema_version: str = "statute-family-graph.v2",
) -> None:
    """Build a minimal namespaced family graph for read-only API tests."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE family_segments (
            segment_id TEXT PRIMARY KEY, ordinal INTEGER UNIQUE, work_id TEXT,
            title TEXT, lang TEXT, jurisdiction TEXT, effective_from TEXT,
            effective_to TEXT, artifact TEXT, source_schema TEXT,
            baseline_tree_hash TEXT, baseline_count INTEGER, change_dates TEXT
        );
        CREATE TABLE family_boundaries (
            boundary_id TEXT PRIMARY KEY, predecessor_segment_id TEXT,
            successor_segment_id TEXT, effective_from TEXT, witness_id TEXT,
            witness_text TEXT, rule_id TEXT, relation_status TEXT, effects_json TEXT
        );
        CREATE TABLE family_boundary_effects (
            boundary_id TEXT, effect_ordinal INTEGER, effect TEXT,
            witness_id TEXT, witness_text TEXT, rule_id TEXT,
            source_locator TEXT, scope TEXT, effective_until TEXT,
            PRIMARY KEY (boundary_id, effect_ordinal)
        );
        CREATE TABLE family_matches (
            boundary_id TEXT, row_ordinal INTEGER, predecessor_address TEXT,
            successor_address TEXT, status TEXT, raw_status TEXT, rule_id TEXT,
            evidence_json TEXT, candidates_json TEXT, predecessor_text TEXT,
            successor_text TEXT, PRIMARY KEY (boundary_id, row_ordinal)
        );
        CREATE TABLE family_timeline_points (
            point_id TEXT PRIMARY KEY, axis_ordinal INTEGER UNIQUE, axis_date TEXT,
            segment_id TEXT, point_kind TEXT, local_checkpoint_date TEXT,
            verification_kind TEXT, tree_hash TEXT, active_node_count INTEGER,
            boundary_id TEXT
        );
        """
    )
    if schema_version == "statute-family-graph.v2":
        con.executescript(
            """
            CREATE TABLE segment_derivation_edges (
                segment_id TEXT NOT NULL, edge_id TEXT NOT NULL,
                derivation_kind TEXT, relation_kind TEXT, authority_plane TEXT,
                verification_level TEXT, assessment_id TEXT, source_ref TEXT,
                target_ref TEXT NOT NULL, edge_status TEXT, edge_json TEXT,
                PRIMARY KEY (segment_id, edge_id, target_ref)
            );
            CREATE TABLE segment_derivation_assessments (
                segment_id TEXT NOT NULL, assessment_id TEXT NOT NULL,
                status TEXT NOT NULL, basis_ref TEXT NOT NULL,
                derived_ref TEXT NOT NULL, assessment_json TEXT NOT NULL,
                PRIMARY KEY (segment_id, assessment_id)
            );
            CREATE TABLE segment_derivation_residuals (
                segment_id TEXT NOT NULL, residual_id TEXT NOT NULL,
                occurrence_index INTEGER NOT NULL, kind TEXT NOT NULL,
                residual_json TEXT NOT NULL,
                PRIMARY KEY (segment_id, residual_id, occurrence_index)
            );
            """
        )
    metadata = {
        "schema": schema_version,
        "schema_version": schema_version,
        "family_id": family_id,
        "statute_id": family_id,
        "title": "Synthetic regime",
        "jurisdiction": "fi",
        "lang": "fi",
        "family_aliases": ["1/2000", "2/2020"],
        "family_segments": ["segment:1/2000", "segment:2/2020"],
    }
    con.executemany(
        "INSERT INTO meta VALUES (?, ?)",
        [(key, json.dumps(value)) for key, value in metadata.items()],
    )
    con.executemany(
        "INSERT INTO family_segments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            ("segment:1/2000", 0, "1/2000", "Old", "fi", "fi", None, "2020-01-01", "old.db", "transition-graph.v2" if schema_version.endswith(".v2") else "transition-graph.v1", "h1", 1, "[]"),
            ("segment:2/2020", 1, "2/2020", "New", "fi", "fi", "2020-01-01", None, "new.db", "transition-graph.v2" if schema_version.endswith(".v2") else "transition-graph.v1", "h2", 1, "[]"),
        ],
    )
    con.execute(
        "INSERT INTO family_boundaries VALUES (?,?,?,?,?,?,?,?,?)",
        ("boundary:1", "segment:1/2000", "segment:2/2020", "2020-01-01", "witness:1", "old ends", "test.edge", "accepted", '["work_repeal"]'),
    )
    con.execute(
        "INSERT INTO family_boundary_effects VALUES (?,?,?,?,?,?,?,?,?)",
        ("boundary:1", 0, "work_repeal", "witness:repeal", "old ends", "test.repeal", "section:200", "predecessor_work", None),
    )
    con.execute(
        "INSERT INTO family_matches VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("boundary:1", 0, "section:1", None, "unmapped_predecessor", "unmapped_predecessor", "test.match", "{}", "[]", "old", None),
    )
    con.executemany(
        "INSERT INTO family_timeline_points VALUES (?,?,?,?,?,?,?,?,?,?)",
        [
            ("point:old", 0, None, "segment:1/2000", "origin", None, "baseline_hash", "h1", 1, None),
            ("point:new", 1, "2020-01-01", "segment:2/2020", "origin", None, "baseline_hash", "h2", 1, "boundary:1"),
        ],
    )
    con.commit()
    con.close()


def make_transition_dir(tmp_path: Path) -> Path:
    """Write a synthetic transition db using the viewer naming convention."""
    directory = tmp_path / "viewer-data"
    directory.mkdir(exist_ok=True)
    if not (directory / "9-2023.db").exists():
        make_synthetic_transition_db(directory / "9-2023.db")
    return directory
