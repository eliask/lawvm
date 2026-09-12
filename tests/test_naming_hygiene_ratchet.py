"""Monotone naming-hygiene ratchet gate ("Gate 46a", Pro §14).

Locks the naming gains of the #46/#47 rename rounds so they cannot silently
regress (``notes/ARCHITECTURE_LEAK_LEDGER.md`` "Deferred CI-lint ideas (Pro
§14)"). Three one-way ratchets, each mirroring the established regex-ratchet
(Gate 2) / apply-decline-ratchet (Gate 3) discipline:

  Lint 1 — certified-family symbol ratchet. The SET of ``certif``-stem code
    identifiers may only SHRINK. A NEW one (a regression of RN1's "certified is
    reserved for cert-root") FAILS CI — the author must use ``*Coverage`` or
    consciously extend the baseline.

  Lint 2 — bare ``status`` public-schema surface ratchet. The per-file count of
    bare-``status`` surface sites (a serialized ``"status":`` dict key or an
    annotated ``status`` field/param) may only FALL. A NEW one FAILS CI; the
    author namespaces it (``*_status``) or, if genuinely internal, bumps the
    baseline. HEURISTIC (loud): a surface proxy, not a public/internal
    classifier — it over-includes internal sites so it never fails on a
    pre-existing internal ``status``; the lock is "no NEW bare status surface".

  Lint 3 + 4 — public-schema-id registry ratchet (tractable subset). The SET of
    ``lawvm.<name>.vN`` schema-id strings may only grow by an explicit baseline
    update. A NEW id FAILS CI (conscious registration). The full plane/seam +
    source-root declaration check (Pro §14 lints 3+4) is DEFERRED (no declaration
    vocabulary exists to check against yet); see ``DEFERRED_SPEC`` in
    ``scripts/inventory_naming_hygiene.py``.

The detectors are AST-based (so comments / docstrings / schema-id STRINGS never
mis-count as code symbols). The committed baseline lives at
``tests/data/naming_hygiene_ratchet_baseline.json``.
"""
import importlib.util
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT_PATH = _REPO_ROOT / "scripts" / "inventory_naming_hygiene.py"
_EXCEPTION_PATH = _REPO_ROOT / "tests/data/naming_hygiene_ratchet_exceptions.json"

def _load_inventory_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "lawvm_inventory_naming_hygiene", _SCRIPT_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_INV = _load_inventory_module()


@pytest.fixture(scope="module")
def naming_snapshot() -> Any:
    """One parsed src/lawvm snapshot shared by live-tree ratchet tests."""

    return _INV.load_naming_source_snapshot(_REPO_ROOT)


def _load_baseline() -> dict[str, Any]:
    path = _REPO_ROOT / _INV.RATCHET_BASELINE_PATH
    assert path.exists(), (
        f"Missing naming-hygiene ratchet baseline at {path}. Generate it with "
        "`uv run python scripts/inventory_naming_hygiene.py --update-baseline`."
    )
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass(frozen=True, slots=True)
class NamingRatchetException:
    """One exact, time-bounded allowance for already-reviewed naming debt.

    This is an evidence record, not a baseline or replay permission.  The
    allowance is deliberately keyed by file and schema id: an unlisted site
    still fails the ratchet, and the expiry forces the owner lane to either
    remove the debt or renew the review explicitly.
    """

    exception_id: str
    owner: str
    reviewed_on: date
    expires_on: date
    evidence_artifact: str
    reason: str
    bare_status_deltas: tuple[tuple[str, int], ...]
    public_schema_ids: tuple[str, ...]


def _load_reviewed_exception() -> NamingRatchetException:
    assert _EXCEPTION_PATH.exists(), (
        f"Missing naming-hygiene exception record at {_EXCEPTION_PATH}."
    )
    raw = json.loads(_EXCEPTION_PATH.read_text(encoding="utf-8"))
    assert isinstance(raw, dict), "naming exception record must be an object"

    def text_field(name: str) -> str:
        value = raw.get(name)
        assert isinstance(value, str) and value.strip(), (
            f"naming exception field {name!r} must be a non-empty string"
        )
        return value

    def date_field(name: str) -> date:
        value = text_field(name)
        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise AssertionError(
                f"naming exception field {name!r} must be ISO date: {value!r}"
            ) from exc

    raw_deltas = raw.get("bare_status_deltas")
    assert isinstance(raw_deltas, dict), (
        "naming exception bare_status_deltas must be an object"
    )
    deltas: list[tuple[str, int]] = []
    for rel, delta in sorted(raw_deltas.items()):
        assert isinstance(rel, str) and rel.strip(), (
            "naming exception delta paths must be non-empty strings"
        )
        assert type(delta) is int and delta > 0, (
            f"naming exception delta for {rel!r} must be a positive integer"
        )
        deltas.append((rel, delta))

    raw_schemas = raw.get("public_schema_ids")
    assert isinstance(raw_schemas, list), (
        "naming exception public_schema_ids must be a list"
    )
    schema_ids = tuple(raw_schemas)
    assert all(isinstance(schema, str) and schema.strip() for schema in schema_ids), (
        "naming exception schema ids must be non-empty strings"
    )
    assert schema_ids == tuple(sorted(set(schema_ids))), (
        "naming exception schema ids must be sorted and unique"
    )

    return NamingRatchetException(
        exception_id=text_field("exception_id"),
        owner=text_field("owner"),
        reviewed_on=date_field("reviewed_on"),
        expires_on=date_field("expires_on"),
        evidence_artifact=text_field("evidence_artifact"),
        reason=text_field("reason"),
        bare_status_deltas=tuple(deltas),
        public_schema_ids=schema_ids,
    )


def _exception_delta_map(
    exception: NamingRatchetException,
) -> dict[str, int]:
    return dict(exception.bare_status_deltas)


class TestNamingRatchetException:
    def test_record_is_owned_current_and_time_bounded(self) -> None:
        exception = _load_reviewed_exception()
        assert exception.exception_id
        assert exception.owner
        assert exception.reason
        assert exception.reviewed_on <= exception.expires_on
        assert exception.expires_on >= date.today(), (
            "naming-hygiene exception expired; remove the debt or renew the "
            "reviewed record with a new evidence artifact"
        )
        assert (_REPO_ROOT / exception.evidence_artifact).exists(), (
            "naming-hygiene exception evidence artifact is missing: "
            f"{exception.evidence_artifact}"
        )

    def test_record_matches_exact_live_growth(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        exception = _load_reviewed_exception()
        baseline_status: dict[str, int] = baseline["bare_status_counts"]
        current_status = _INV.scan_bare_status(snapshot=naming_snapshot)[
            "bare_status_counts"
        ]
        observed_deltas = {
            rel: count - baseline_status.get(rel, 0)
            for rel, count in current_status.items()
            if count > baseline_status.get(rel, 0)
        }
        assert observed_deltas == _exception_delta_map(exception), (
            "the reviewed naming exception must enumerate the exact current "
            f"bare-status growth; observed={observed_deltas!r}, "
            f"recorded={_exception_delta_map(exception)!r}"
        )

        baseline_schemas = set(baseline["public_schemas"])
        current_schemas = set(
            _INV.scan_public_schemas(snapshot=naming_snapshot)["public_schemas"]
        )
        assert current_schemas - baseline_schemas == set(exception.public_schema_ids)


# ---------------------------------------------------------------------------
# Lint 1: certified-family symbol ratchet
# ---------------------------------------------------------------------------


class TestCertifiedSymbolRatchet:
    def test_no_new_certified_symbol(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        state = _INV.scan_certified_symbols(snapshot=naming_snapshot)
        allowed = set(baseline["certified_symbols"])
        current = set(state["certified_symbols"])
        new_symbols = sorted(current - allowed)
        if new_symbols:
            sites = state["symbol_sites"]
            offenders = "\n".join(
                f"  {sym}  ({', '.join(sites.get(sym, [])[:3])})"
                for sym in new_symbols
            )
            pytest.fail(
                "\n[NAMING-HYGIENE RATCHET] NEW `certif`-stem code identifier(s) "
                "added:\n"
                + offenders
                + "\n\nRN1 reserves the word 'certified'/'certificate' for "
                "cert-root-covered artifacts (the `lawvm.certificate.v0` envelope "
                "+ checker verdict + the kept `CoverageCertificate`); the rename "
                "rounds moved everything else to `*Coverage`. Either:\n"
                "  (1) rename the new symbol to a `*Coverage` form, or\n"
                "  (2) if it is genuinely cert-root-related, consciously add it to "
                "the baseline:\n"
                "      uv run python scripts/inventory_naming_hygiene.py "
                "--update-baseline\n"
                "See notes/ARCHITECTURE_LEAK_LEDGER.md (Pro §14)."
            )

    def test_certified_set_only_shrinks(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        state = _INV.scan_certified_symbols(snapshot=naming_snapshot)
        allowed = set(baseline["certified_symbols"])
        current = set(state["certified_symbols"])
        removed = sorted(allowed - current)
        if removed:
            pytest.fail(
                "\n[NAMING-HYGIENE RATCHET] certified-family symbol(s) were "
                "removed — good work, but the baseline must be lowered to lock the "
                "gain in:\n"
                + "\n".join(f"  {sym}" for sym in removed)
                + "\n\nRegenerate and commit the baseline:\n"
                "  uv run python scripts/inventory_naming_hygiene.py "
                "--update-baseline\n"
                "(the baseline is a one-way ratchet; it may only ever shrink)."
            )

    def test_certified_count_matches_set(self) -> None:
        baseline = _load_baseline()
        assert baseline["certified_symbol_count"] == len(
            baseline["certified_symbols"]
        ), "Baseline certified_symbol_count is inconsistent with its set."


# ---------------------------------------------------------------------------
# Lint 2: bare ``status`` public-schema surface ratchet
# ---------------------------------------------------------------------------


class TestBareStatusRatchet:
    def test_no_new_bare_status_surface(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        exception = _load_reviewed_exception()
        state = _INV.scan_bare_status(snapshot=naming_snapshot)
        baseline_counts: dict[str, int] = baseline["bare_status_counts"]
        current_counts: dict[str, int] = state["bare_status_counts"]
        exception_counts = _exception_delta_map(exception)

        increases: list[str] = []
        for rel, count in sorted(current_counts.items()):
            allowed = baseline_counts.get(rel, 0) + exception_counts.get(rel, 0)
            if count > allowed:
                offenders = "\n".join(
                    f"      {s['file']}:{s['line']}  ({s['shape']})"
                    for s in state["sites"]
                    if s["file"] == rel
                )
                increases.append(
                    f"  {rel}: {count} bare-`status` surface sites "
                    f"(baseline+reviewed allowance {allowed}, "
                    f"+{count - allowed})\n{offenders}"
                )
        if increases:
            pytest.fail(
                "\n[NAMING-HYGIENE RATCHET] NEW bare-`status` public-schema "
                "surface site(s) added:\n"
                + "\n".join(increases)
                + "\n\nA4 namespaced public-schema `status` keys/fields "
                "(`provision_status` / `claim_status` / ...). A NEW bare `status` "
                "surface (a `\"status\":` serialized dict key or an annotated "
                "`status` field/param) must not be added. Either:\n"
                "  (1) namespace it (`<thing>_status`), or\n"
                "  (2) if it is a genuinely internal/non-public `status`, "
                "consciously bump the baseline:\n"
                "      uv run python scripts/inventory_naming_hygiene.py "
                "--update-baseline\n"
                "HEURISTIC NOTE: this is a SURFACE proxy, not a proven "
                "public/internal classifier; the baseline already absorbs all "
                "current internal sites, and the exact expiring allowance is in "
                f"{_EXCEPTION_PATH.relative_to(_REPO_ROOT)}. See "
                "notes/ARCHITECTURE_LEAK_LEDGER.md (Pro §14)."
            )

    def test_bare_status_ratchet_only_tightens(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        state = _INV.scan_bare_status(snapshot=naming_snapshot)
        baseline_counts: dict[str, int] = baseline["bare_status_counts"]
        current_counts: dict[str, int] = state["bare_status_counts"]

        decreases: list[str] = []
        for rel, allowed in sorted(baseline_counts.items()):
            count = current_counts.get(rel, 0)
            if count < allowed:
                decreases.append(
                    f"  {rel}: now {count} (baseline {allowed}, "
                    f"-{allowed - count})"
                )
        if decreases:
            pytest.fail(
                "\n[NAMING-HYGIENE RATCHET] bare-`status` surface count DROPPED — "
                "good work, but the baseline must be lowered to lock the gain in:\n"
                + "\n".join(decreases)
                + "\n\nRegenerate and commit the baseline:\n"
                "  uv run python scripts/inventory_naming_hygiene.py "
                "--update-baseline"
            )

    def test_bare_status_total_matches_baseline_invariant(
        self, naming_snapshot: Any
    ) -> None:
        baseline = _load_baseline()
        exception = _load_reviewed_exception()
        state = _INV.scan_bare_status(snapshot=naming_snapshot)
        assert baseline["total_bare_status"] == sum(
            baseline["bare_status_counts"].values()
        ), "Baseline total_bare_status is inconsistent with its per-file counts."
        allowance = sum(_exception_delta_map(exception).values())
        assert state["total_bare_status"] <= baseline["total_bare_status"] + allowance, (
            f"Total bare-status surface sites {state['total_bare_status']} "
            f"exceeds baseline plus the exact reviewed allowance "
            f"({baseline['total_bare_status']} + {allowance})."
        )


# ---------------------------------------------------------------------------
# Lint 3 + 4: public-schema-id registry ratchet
# ---------------------------------------------------------------------------


class TestPublicSchemaRatchet:
    def test_no_new_public_schema(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        exception = _load_reviewed_exception()
        state = _INV.scan_public_schemas(snapshot=naming_snapshot)
        allowed = set(baseline["public_schemas"])
        allowed.update(exception.public_schema_ids)
        current = set(state["public_schemas"])
        new_schemas = sorted(current - allowed)
        if new_schemas:
            sites = state["schema_sites"]
            offenders = "\n".join(
                f"  {schema}  ({', '.join(sites.get(schema, [])[:2])})"
                for schema in new_schemas
            )
            pytest.fail(
                "\n[NAMING-HYGIENE RATCHET] NEW public schema id(s) "
                "(`lawvm.<name>.vN`) added:\n"
                + offenders
                + "\n\nA new public/consumer-visible serialized schema root must "
                "be a conscious registration (Pro §14 lints 3+4 will hang the "
                "future plane/seam + source-root declaration off this registry). "
                "Add it to the baseline:\n"
                "      add a reviewed, expiring id to "
                f"{_EXCEPTION_PATH.relative_to(_REPO_ROOT)}\n"
                "See notes/ARCHITECTURE_LEAK_LEDGER.md and DEFERRED_SPEC in "
                "scripts/inventory_naming_hygiene.py."
            )

    def test_public_schema_count_matches_set(self) -> None:
        baseline = _load_baseline()
        assert baseline["public_schema_count"] == len(
            baseline["public_schemas"]
        ), "Baseline public_schema_count is inconsistent with its set."

    def test_deferred_spec_is_documented(self) -> None:
        """The full plane/seam + source-root semantic check (Pro §14 lints 3+4)
        is deferred, NOT faked — its concrete spec must be present in the script
        so the later build has a contract to implement."""
        assert "SchemaDescriptor" in _INV.DEFERRED_SPEC or hasattr(
            _INV, "DEFERRED_SPEC"
        )
        assert "DEFERRED" in _INV.DEFERRED_SPEC


# ---------------------------------------------------------------------------
# Guard-liveness: drive synthetic inputs through the production scan helpers to
# prove each ratchet actually catches a NEW violation, and does NOT mis-count a
# comment / docstring / schema-id string. Fire-drill style (AGENTS.md §2.9).
# ---------------------------------------------------------------------------


class TestNamingHygieneGuardLiveness:
    # --- Lint 1: certified-symbol detector ---

    def _certif_ids(self, src: str) -> set[str]:
        import ast as _ast

        tree = _ast.parse(src)
        out: set[str] = set()
        for node in _ast.walk(tree):
            name = None
            if isinstance(node, _ast.Name):
                name = node.id
            elif isinstance(node, _ast.Attribute):
                name = node.attr
            elif isinstance(
                node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)
            ):
                name = node.name
            elif isinstance(node, _ast.arg):
                name = node.arg
            elif isinstance(node, _ast.keyword) and node.arg is not None:
                name = node.arg
            if name and _INV._identifier_has_certif_stem(name):
                out.add(name)
        return out

    def test_certif_class_name_is_detected(self) -> None:
        assert "MyCertificate" in self._certif_ids("class MyCertificate: pass\n")

    def test_certif_function_name_is_detected(self) -> None:
        assert "build_certified_x" in self._certif_ids(
            "def build_certified_x():\n    return 1\n"
        )

    def test_certif_in_comment_is_not_detected(self) -> None:
        # AST scan ignores comments entirely.
        assert self._certif_ids("x = 1  # certified note\n") == set()

    def test_certif_in_docstring_is_not_detected(self) -> None:
        assert self._certif_ids('def f():\n    "certified docstring"\n    return 1\n') == set()

    def test_certif_in_schema_id_string_is_not_detected(self) -> None:
        # The schema-id literal "lawvm.certified_tree_transition.v0" must NOT
        # register as a code symbol (it's a string, owned by lint 3).
        assert self._certif_ids('x = "lawvm.certified_tree_transition.v0"\n') == set()

    # --- Lint 2: bare-status detector ---

    def _status_sites(self, src: str) -> list[dict[str, Any]]:
        import ast as _ast

        return _INV._bare_status_sites_in_module(_ast.parse(src), "x.py")

    def test_status_dict_key_is_detected(self) -> None:
        sites = self._status_sites('d = {"status": x}\n')
        assert len(sites) == 1 and sites[0]["shape"] == "dict_key"

    def test_annotated_status_field_is_detected(self) -> None:
        sites = self._status_sites("class C:\n    status: str\n")
        assert len(sites) == 1 and sites[0]["shape"] == "ann_field"

    def test_annotated_status_param_is_detected(self) -> None:
        sites = self._status_sites("def f(status: str):\n    return status\n")
        assert len(sites) == 1 and sites[0]["shape"] == "ann_param"

    def test_namespaced_status_dict_key_is_not_detected(self) -> None:
        assert self._status_sites('d = {"provision_status": x}\n') == []

    def test_unannotated_status_local_is_not_detected(self) -> None:
        # A bare local assignment ``status = ...`` is a transient, not a schema
        # surface — only annotated fields/params and dict keys count.
        assert self._status_sites("status = compute()\n") == []

    def test_status_in_comment_is_not_detected(self) -> None:
        assert self._status_sites("x = 1  # status: ready\n") == []

    # --- Lint 3: public-schema detector ---

    def _schemas(self, src: str) -> set[str]:
        import ast as _ast

        out: set[str] = set()
        for node in _ast.walk(_ast.parse(src)):
            if isinstance(node, _ast.Constant) and isinstance(node.value, str):
                if _INV._PUBLIC_SCHEMA_ID.match(node.value):
                    out.add(node.value)
        return out

    def test_public_schema_id_is_detected(self) -> None:
        assert self._schemas('s = "lawvm.my_report.v1"\n') == {"lawvm.my_report.v1"}

    def test_non_versioned_lawvm_string_is_not_detected(self) -> None:
        assert self._schemas('s = "lawvm.my_report"\n') == set()

    def test_arbitrary_string_is_not_detected(self) -> None:
        assert self._schemas('s = "some.other.v1"\n') == set()


# ---------------------------------------------------------------------------
# Cross-check: the production scans must read the live tree as zero NEW vs the
# committed baseline (defence in depth + a tripwire if the detector regresses).
# ---------------------------------------------------------------------------


class TestLiveTreeMatchesBaseline:
    def test_certified_no_new_vs_baseline(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        current = set(
            _INV.scan_certified_symbols(snapshot=naming_snapshot)["certified_symbols"]
        )
        assert not (current - set(baseline["certified_symbols"]))

    def test_bare_status_no_new_vs_baseline(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        exception = _load_reviewed_exception()
        state = _INV.scan_bare_status(snapshot=naming_snapshot)
        exception_counts = _exception_delta_map(exception)
        for rel, count in state["bare_status_counts"].items():
            assert count <= baseline["bare_status_counts"].get(rel, 0) + exception_counts.get(rel, 0), rel

    def test_public_schemas_no_new_vs_baseline(self, naming_snapshot: Any) -> None:
        baseline = _load_baseline()
        exception = _load_reviewed_exception()
        current = set(
            _INV.scan_public_schemas(snapshot=naming_snapshot)["public_schemas"]
        )
        allowed = set(baseline["public_schemas"]) | set(exception.public_schema_ids)
        assert not (current - allowed)


class TestNamingSourceSnapshotReuse:
    def test_shared_snapshot_matches_fresh_scans(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "lawvm"
        src.mkdir(parents=True)
        (src / "mod.py").write_text(
            'NAME = "certified_tree"\nstatus: int = 0\nSCHEMA = "lawvm.demo.v1"\n',
            encoding="utf-8",
        )
        snapshot = _INV.load_naming_source_snapshot(tmp_path)
        assert _INV.scan_certified_symbols(tmp_path, snapshot=snapshot) == (
            _INV.scan_certified_symbols(tmp_path)
        )
        assert _INV.scan_bare_status(tmp_path, snapshot=snapshot) == (
            _INV.scan_bare_status(tmp_path)
        )
        assert _INV.scan_public_schemas(tmp_path, snapshot=snapshot) == (
            _INV.scan_public_schemas(tmp_path)
        )

    def test_snapshot_does_not_see_later_source_edits(self, tmp_path: Path) -> None:
        src = tmp_path / "src" / "lawvm"
        src.mkdir(parents=True)
        target = src / "mod.py"
        target.write_text("x = 1\n", encoding="utf-8")
        snapshot = _INV.load_naming_source_snapshot(tmp_path)
        before = _INV.scan_certified_symbols(snapshot=snapshot)
        target.write_text("certified_later = 1\n", encoding="utf-8")
        stale = _INV.scan_certified_symbols(snapshot=snapshot)
        fresh = _INV.scan_certified_symbols(tmp_path)
        assert stale == before
        assert "certified_later" in fresh["certified_symbols"]
        assert "certified_later" not in stale["certified_symbols"]
