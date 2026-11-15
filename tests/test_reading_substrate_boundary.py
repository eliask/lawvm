'Substrate⊥engine import firewall — the "make-the-split-cheap" ratchet (T1.4).\n\nThis ratchet is the bridge that keeps\nthe in-place lawvm substrate import-clean today so the future port stays a move.\n\nIT DOES NOT MOVE ANYTHING. This\nfile is purely a one-way import boundary ratchet, in the family of\n``tests/test_module_role_consistency.py`` and the determinism firewall in\n``scripts/inventory_module_roles.py`` (whole-import-graph scan -> invariant ->\nfail on violation).\n\n\n  * ``src/lawvm/ingest/**``            — every ingest module (born-digital text\n                                          extraction, corroboration, suspect\n                                          regions, text-layer repair, coverage\n                                          census, the llm_backends producers, ...).\n  * ``src/lawvm/core/source_document/**`` — the SourceDocument IR + its\n                                          extraction / anchors / composition /\n                                          coverage / adjudication / proposal /\n                                          validation apparatus.\n  * ``src/lawvm/core/op_equivalence.py`` — the jurisdiction-neutral inert-encoding\n                                          fold algebra + ``text_equivalence`` (the\n                                          fidelity text comparator).\n\nTHE RULE (default-deny)\n-----------------------\nA substrate module may import a ``lawvm.*`` target ONLY if the target is:\n  (1) itself a substrate module (intra-substrate is always fine), OR\n  (2) in ``ALLOWED_CORE_LEAVES`` — the explicit allowlist of shared, engine-free\n      leaf utilities under ``lawvm.core`` (declared below, one reason per leaf), OR\n  (3) a bare package-namespace marker (``ALLOWED_PACKAGE_MARKERS`` — namespace\n      ``__init__`` packages that carry no engine code), OR\n  (4) a declared, reasoned entry in ``KNOWN_NONENGINE_IMPORTS`` (the audited\n      non-engine cross-package edges that the extraction will re-point / relocate;\n      these are NOT engine coupling — see each reason).\n\nANY other ``lawvm.*`` import from a substrate module FAILS — in particular any\n``lawvm.core.*`` engine module NOT on the leaf allowlist, or any\n``lawvm.finland.*`` / ``lawvm.uk_legislation.*`` / ``lawvm.eu.*`` / ... amendment\nengine module. Static, ``TYPE_CHECKING``, lazy function-body, and\n``importlib.import_module("...")`` imports all count (the graph builder folds them\ntogether) — a lazily-reached engine module is still a dependency the extraction\nwould have to carry.\n\nThe allowlists are DECLARED constants: adding a leaf or a cross-import exception\nlater is a conscious, reviewed edit (like ``DEAD_ALLOWLIST`` in\n``test_module_role_consistency.py``), never a silent widening.\n\nCOUPLING AUDIT (2026-08-09, re-verified by scan here)\n-----------------------------------------------------\nThe substrate imports ZERO amendment/PIT/dimension ENGINE code. Its only\nnon-substrate ``lawvm.core`` imports are the five leaf utilities on\n``ALLOWED_CORE_LEAVES`` plus the generic frozen-value and projection-row\nvalidators added for typed source/document carriers. Two non-engine\ncross-package edges exist (both from the\nOPTIONAL, firewalled ``mineru_producer`` table backend) and are declared in\n``KNOWN_NONENGINE_IMPORTS`` with the one-line extraction fix each needs.\n'
from pathlib import Path
from typing import Any

from scripts import inventory_module_roles as _INV

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC_ROOT = _REPO_ROOT / "src"

# ---------------------------------------------------------------------------
# The substrate set — defined STRUCTURALLY (by path), verified against the tree.
# ---------------------------------------------------------------------------

#: The single-file substrate module (the neutral fold algebra + text_equivalence).
_SUBSTRATE_SINGLE_MODULE = "lawvm.core.op_equivalence"

#: Package prefixes whose every descendant (and the package marker itself) is
#: substrate. A module ``m`` is substrate iff it equals one of these packages,
#: starts with ``"<pkg>."``, or equals ``_SUBSTRATE_SINGLE_MODULE``.
_SUBSTRATE_PACKAGES = (
    "lawvm.ingest",
    "lawvm.core.source_document",
)

#: The three declared substrate roots, asserted to resolve to real tree paths so a
#: rename/move cannot silently empty the set (guard-liveness).
_SUBSTRATE_ROOT_PATHS = (
    _SRC_ROOT / "lawvm" / "ingest",
    _SRC_ROOT / "lawvm" / "core" / "source_document",
    _SRC_ROOT / "lawvm" / "core" / "op_equivalence.py",
)


def _is_substrate(mod: str) -> bool:
    if mod == _SUBSTRATE_SINGLE_MODULE:
        return True
    return any(
        mod == pkg or mod.startswith(pkg + ".") for pkg in _SUBSTRATE_PACKAGES
    )


# ---------------------------------------------------------------------------
# The allowlists — DECLARED constants (a later edit is conscious, not silent).
# ---------------------------------------------------------------------------

#: Shared, ENGINE-FREE leaf utilities under ``lawvm.core`` a substrate module may
#: import. Derived from the current clean tree AND verified by scan. Each is a pure data /
#: helper module with no amendment/PIT/dimension logic; each is a ``foundation/``
#: hoist candidate when the physical split happens. One reason per leaf:
ALLOWED_CORE_LEAVES: dict[str, str] = {
    "lawvm.core.ir": (
        "The neutral IR value types (IRStatute/IRSection/... dataclasses). Pure "
        "data model shared by reading + engine; no amendment logic."
    ),
    "lawvm.core.semantic_types": (
        "Small typed enums/newtypes for semantic tagging. Pure vocabulary; carries "
        "no engine behaviour."
    ),
    "lawvm.core.regex_safety": (
        "Backtracking-safe regex compile/scan helpers. A generic safety utility, "
        "jurisdiction- and phase-agnostic."
    ),
    "lawvm.core.unicode_folds": (
        "Deterministic Unicode normalization / confusable-fold tables. A pure "
        "text-normalization leaf used by fidelity comparison."
    ),
    "lawvm.core.provenance_graph": (
        "Content-addressed provenance/evidence graph primitives. A neutral "
        "evidence substrate for downstream observation and evidence graphs."
    ),
    "lawvm.core.frozen_values": (
        "Immutable mapping and JSON-safe value helpers used by source-document "
        "carriers; pure data handling with no amendment/PIT logic."
    ),
    "lawvm.core.projection_rows": (
        "Strict typed-row validation for projection/transport boundaries; it "
        "preserves carrier shape without interpreting legal state."
    ),
    "lawvm.core.dehyphenate": (
        "Canonical soft/discretionary hyphen fold for reading-layer text. Pure "
        "text normalization with no amendment/PIT logic."
    ),
    "lawvm.core.farchive_paths": (
        "Engine-free farchive data-root precedence resolver shared by the "
        "ingest stores and the corpus store. Pure path resolution; no corpus or "
        "amendment authority."
    ),
    "lawvm.core.prompt_fingerprint": (
        "Content-addressed prompt/vocabulary fingerprint helper for cache keys. "
        "Pure digest composition with no I/O or replay authority."
    ),
    "lawvm.substrate.canonical_json": (
        "Substrate identity encoding for canonical JSON bytes and semantic hashes. "
        "Engine-free trust-spine helper shared by source-document carriers."
    ),
}

#: Bare package-namespace markers a ``from lawvm.core import x`` style edge may
#: touch. These are ``__init__`` namespace packages that carry NO engine code
#: (``lawvm.core/__init__.py`` is a docstring-only namespace; ``lawvm/__init__.py``
#: is the top package). Substrate sub-packages (``lawvm.ingest``,
#: ``lawvm.core.source_document``) are already allowed via ``_is_substrate``.
ALLOWED_PACKAGE_MARKERS: frozenset[str] = frozenset(
    {
        "lawvm",
        "lawvm.core",
    }
)

#: Audited NON-ENGINE cross-package edges present on the current tree. Both come
#: from the OPTIONAL, firewalled ``mineru_producer`` external table backend, and
#: neither is amendment/PIT/dimension engine code. They are declared here (not
#: silently swept) with the exact one-line move the extraction needs, so the
#: ratchet stays GREEN while these two known warts remain VISIBLE and any NEW
#: non-allowed import still FAILS. Removing an entry once its edge is gone is a
#: conscious edit.
KNOWN_NONENGINE_IMPORTS: dict[str, str] = {
    "lawvm.finland.op_equivalence": (
        "NOT engine code: a 35-line PURE RE-EXPORT shim of the substrate's own "
        "`lawvm.core.op_equivalence` (it re-exports `text_equivalence` / the fold "
        "API unchanged). `mineru_producer` imports `text_equivalence` through this "
        "finland-namespaced alias. EXTRACTION FIX (one line): re-point "
        "`mineru_producer` to `from lawvm.core.op_equivalence import "
        "text_equivalence`. Guarded by `test_finland_op_equivalence_is_substrate_"
        "reexport` so a future engine-ward repurposing of this module trips."
    ),
    "lawvm.tools.fi_appendix_structure": (
        "NOT engine code: the FI appendix-TABLE structure-recovery / verification "
        "tool. It is itself reading/verification-domain (its own imports are all "
        "substrate: source_document.*, ingest.corroboration, ingest.visual, the "
        "llm_backends producers) — it consumes the substrate, it is not the "
        "amendment engine. `mineru_producer` reaches it for typed cell-divergence "
        "carriers + bbox recovery. EXTRACTION FIX: relocate this appendix tool "
        "alongside the substrate or behind an adapter."
    ),
}


# ---------------------------------------------------------------------------
# The scan (import graph reused from the inventory script).
# ---------------------------------------------------------------------------


def _scan() -> dict[str, Any]:
    graph = _INV.build_import_graph(_SRC_ROOT)
    all_mods = set(graph["modules"])
    edges: dict[str, list[str]] = graph["edges"]
    substrate = sorted(m for m in all_mods if _is_substrate(m))
    return {
        "all_mods": all_mods,
        "edges": edges,
        "substrate": substrate,
        "parse_failures": graph["parse_failures"],
    }


_STATE = _scan()


def _classify_import(importer: str, target: str) -> str | None:
    """Return a violation REASON if ``importer`` (substrate) importing ``target``
    breaches the boundary, else ``None`` (allowed).

    Only ``lawvm.*`` targets are governed; third-party/stdlib imports are ignored.
    Pure function so the guard-liveness self-tests can drive synthetic edges.
    """
    if not target.startswith("lawvm."):
        return None
    if _is_substrate(target):
        return None  # intra-substrate
    if target in ALLOWED_CORE_LEAVES:
        return None
    if target in ALLOWED_PACKAGE_MARKERS:
        return None
    if target in KNOWN_NONENGINE_IMPORTS:
        return None
    return (
        f"{importer} imports {target} — a non-substrate lawvm module that is not "
        "an allowlisted leaf utility, package marker, or declared non-engine "
        "exception. If this is the amendment/PIT/dimension engine, the substrate "
        "must remain independent of it."
    )


def _boundary_violations() -> list[str]:
    out: list[str] = []
    for mod in _STATE["substrate"]:
        for target in _STATE["edges"].get(mod, ()):
            reason = _classify_import(mod, target)
            if reason is not None:
                out.append(reason)
    return sorted(out)


# ---------------------------------------------------------------------------
# Integrity / guard-liveness of the scan itself.
# ---------------------------------------------------------------------------


class TestScanIntegrity:
    def test_no_parse_failures(self) -> None:
        assert not _STATE["parse_failures"], (
            "AST parse failures while building the import graph:\n  "
            + "\n  ".join(_STATE["parse_failures"])
        )

    def test_substrate_roots_resolve(self) -> None:
        """The three declared substrate roots must exist on disk — a rename/move
        that emptied the set would otherwise make this ratchet vacuously pass."""
        missing = [str(p) for p in _SUBSTRATE_ROOT_PATHS if not p.exists()]
        assert not missing, (
            "Declared substrate root(s) not found (the substrate set would be "
            "silently emptied):\n  " + "\n  ".join(missing)
        )

    def test_substrate_set_is_populated(self) -> None:
        subs = _STATE["substrate"]
        assert len(subs) >= 25, (
            f"Substrate set unexpectedly small ({len(subs)} modules); the path "
            "predicate likely stopped matching. Expected the full ingest/** + "
            "core/source_document/** + op_equivalence.py population."
        )
        assert _SUBSTRATE_SINGLE_MODULE in subs
        assert "lawvm.ingest.corroboration" in subs
        assert "lawvm.core.source_document.ir" in subs

    def test_allowlist_targets_are_real_modules(self) -> None:
        """No stale allowlist: every declared leaf / marker / known-import names a
        module that actually exists in the tree (guards typos + renames)."""
        all_mods = _STATE["all_mods"]
        for name in (
            list(ALLOWED_CORE_LEAVES)
            + list(ALLOWED_PACKAGE_MARKERS)
            + list(KNOWN_NONENGINE_IMPORTS)
        ):
            assert name in all_mods, (
                f"Allowlisted target {name!r} is not a real module under src/lawvm "
                "— a rename left the allowlist stale; update the declared constant."
            )


# ---------------------------------------------------------------------------
# The ratchet — GREEN on the current tree; the substrate imports no engine.
# ---------------------------------------------------------------------------


class TestSubstrateBoundary:
    def test_substrate_imports_no_engine(self) -> None:
        violations = _boundary_violations()
        assert not violations, (
            "\n[SUBSTRATE⊥ENGINE FIREWALL] The reading/verification substrate must "
            "not import the amendment/PIT/dimension engine. Offending import(s):\n  "
            + "\n  ".join(violations)
            + "\n\nFix by one of:\n"
            "  (1) import the needed value from a substrate module or a shared leaf "
            "utility instead of the engine;\n"
            "  (2) if you added a genuinely engine-free shared leaf under "
            "lawvm.core, add it to ALLOWED_CORE_LEAVES with a one-line reason;\n"
            "  (3) if this is an audited non-engine cross-package edge, add it to "
            "KNOWN_NONENGINE_IMPORTS with a reason + the extraction fix.\n"
            "Do NOT add an amendment/PIT/dimension engine module to any allowlist."
        )

    def test_finland_op_equivalence_is_substrate_reexport(self) -> None:
        """The `lawvm.finland.op_equivalence` KNOWN_NONENGINE_IMPORTS entry is only
        safe because that module is a PURE RE-EXPORT of the substrate's own
        `lawvm.core.op_equivalence`. Pin that assumption: its direct lawvm imports
        must be lawvm.core.op_equivalence ONLY (no engine). If someone repurposes
        the finland shim to carry engine logic, this fails and forces a re-audit."""
        edges = _STATE["edges"]
        finland_shim = "lawvm.finland.op_equivalence"
        assert finland_shim in _STATE["all_mods"]
        # Exclude the shim's own ancestor package markers (synthetic parent-package
        # edges added by build_import_graph: lawvm, lawvm.finland).
        shim_parts = finland_shim.split(".")
        ancestors = {".".join(shim_parts[:i]) for i in range(1, len(shim_parts))}
        lawvm_targets = {
            t
            for t in edges.get(finland_shim, ())
            if t.startswith("lawvm.") and t not in ancestors
        }
        assert lawvm_targets == {"lawvm.core.op_equivalence"}, (
            f"{finland_shim} is allowlisted as a substrate re-export shim, but it "
            f"now imports {sorted(lawvm_targets)} (expected only "
            "{'lawvm.core.op_equivalence'}). Re-audit before keeping its "
            "KNOWN_NONENGINE_IMPORTS entry."
        )


# ---------------------------------------------------------------------------
# Guard liveness — drive SYNTHETIC edges through the production classifier so the
# gate provably catches a real engine import and provably allows a clean one.
# (Mandatory per test_regex_ratchet / test_module_role_consistency style.)
# ---------------------------------------------------------------------------


class TestRatchetGuardLiveness:
    def test_engine_import_is_flagged(self) -> None:
        """A substrate module importing the amendment/PIT engine FAILS. This is the
        synthetic-violation self-test: it proves the ratchet is not vacuous."""
        for engine in (
            "lawvm.finland.replay_pipeline",
            "lawvm.finland.apply_typed_dispatch",
            "lawvm.core.branch_projection",
            "lawvm.uk_legislation.uk_amendment_replay",
        ):
            reason = _classify_import("lawvm.ingest.born_digital", engine)
            assert reason is not None, (
                f"A substrate module importing engine {engine!r} MUST be flagged; "
                "the firewall regressed to vacuous."
            )

    def test_allowed_leaf_import_is_clean(self) -> None:
        for leaf in ALLOWED_CORE_LEAVES:
            assert _classify_import("lawvm.ingest.lowering", leaf) is None, (
                f"Allowlisted leaf {leaf!r} must not be flagged."
            )

    def test_intra_substrate_import_is_clean(self) -> None:
        assert (
            _classify_import(
                "lawvm.ingest.suspect_region", "lawvm.core.source_document.ir"
            )
            is None
        )
        assert (
            _classify_import(
                "lawvm.ingest.corroboration", "lawvm.core.op_equivalence"
            )
            is None
        )

    def test_thirdparty_import_is_ignored(self) -> None:
        assert _classify_import("lawvm.ingest.visual", "numpy") is None
        assert _classify_import("lawvm.ingest.visual", "pypdfium2") is None

    def test_unlisted_core_module_is_flagged(self) -> None:
        """A NEW lawvm.core module NOT on the leaf allowlist FAILS (default-deny):
        the allowlist must be widened consciously, never bypassed."""
        reason = _classify_import(
            "lawvm.ingest.parsed_store", "lawvm.core.he_branch_parser"
        )
        assert reason is not None
