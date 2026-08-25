"""Anti-drift guard for the Estonia believed_spec catalog.

The catalog (`src/lawvm/tools/spec_ledger_ee_catalog.py`) carries a one-line falsifiable
hypothesis per EE ``witness_rule_id``. This test pins the cataloged fraction at 100% of
the statically discoverable EE rule-id surface, in both directions:

* coverage: every rule-owned ``"ee_…"`` literal in ``src/lawvm/estonia/`` has a
  non-empty catalog entry (no silent gaps when a new rule id is added);
* no dead entries: every catalog key is a real rule-id literal in the estonia source
  (no stale hypotheses for rules that were renamed/removed).

Discovery is by AST over the Estonia frontend, but it follows only typed rule-owned
slots: rule constants, ``rule_id``/``witness_rule_id``/``kind``/``source_family``
carriers, and the small typed metadata surfaces that replay consumes. It does not treat
every string beginning with ``ee_`` as a rule. This matters for identity/source-account
modules, whose schema labels, hash domains, owner names, and pair ids are evidence
metadata rather than believed-spec hypotheses.
"""
import ast
from pathlib import Path
from textwrap import dedent

from lawvm.tools.spec_ledger_discovery import format_uncataloged, locate_rule_ids
from lawvm.tools.spec_ledger_ee_catalog import _EE_RULE_SPECS

_ESTONIA_DIR = Path(__file__).resolve().parents[1] / "src" / "lawvm" / "estonia"
_SRC_ROOT = Path(__file__).resolve().parents[1] / "src"

_RULE_MAPPING_KEYS = frozenset(
    {
        "exclusion_rule",
        "migration_rule",
        "reason_code",
        "rule",
        "rule_id",
        "source_cleanup_rule",
        "source_cleanup_rules",
        "source_family",
        "witness_rule_id",
    }
)

# Documented non-rule ``ee_*`` literals excluded from the rule-id denominator.  Kept in
# sync with the catalog module docstring; if either changes, this test should be updated
# deliberately.
_NON_RULE_LITERALS = frozenset(
    {
        "ee_riigiteataja.farchive",  # default archive filename (fetch.py)
        "ee_fetch_curl_",            # tempfile prefix (fetch.py)
        "ee_snap_",                  # dynamic replay op_id prefix (grafter.py f-string)
        # __all__ function-name exports in replayability_frontier.py (not rule ids):
        "ee_replayability_frontier_for_corpus",
        "ee_replayability_states_to_report",
        # __all__ function-name exports in label_algebra.py (#186 LabelAlgebra) — the
        # public EE label parse function and the algebra-backed sibling-order sort
        # key the grafter routes its inserts through, not witness rule_ids.
        "ee_parse_label",
        "ee_label_sort_key",
        # Confirmed non-rule literals (a coverage tag, a ContextVar name, an
        # f-string label fragment) — NOT witness rule_ids. Pre-existing in the
        # source; added here when the parity-integration audit surfaced them.
        "ee_mentioned",              # coverage tag in a frozenset (coverage_audit.py)
        "ee_raw_source_ctx",         # ContextVar name (peg.py)
        "ee_produced_label=",        # f-string evidence fragment (coverage_audit.py)
        "ee_amending_act:",          # dynamic proof-carrier authorization id prefix
    }
)

def _is_rule_literal(value: str) -> bool:
    """An ``ee_*`` string literal that is a rule id (not a filename / dynamic op-id)."""
    if not value.startswith("ee_"):
        return False
    if value in _NON_RULE_LITERALS:
        return False
    if "." in value:  # filenames / extensions are never rule ids
        return False
    return True


def _assigned_names(node: ast.Assign | ast.AnnAssign) -> tuple[str, ...]:
    """Return simple names bound by an assignment (including tuple targets)."""

    targets = node.targets if isinstance(node, ast.Assign) else (node.target,)
    names: list[str] = []

    def visit(target: ast.AST) -> None:
        if isinstance(target, ast.Name):
            names.append(target.id)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for element in target.elts:
                visit(element)

    for target in targets:
        visit(target)
    return tuple(names)


def _is_rule_owned_literal(
    node: ast.Constant,
    parents: dict[ast.AST, ast.AST],
) -> bool:
    """Recognize a literal only at an owned rule/effect carrier seam.

    A package-wide prefix scan confuses hash-domain/schema/owner strings with rule
    ids.  This small AST recognizer follows the semantic field names that actually
    carry EE rule witnesses.  It deliberately does not infer ownership from the
    value's spelling (or from a nearby ``rule_id`` string key).
    """

    ancestors: list[ast.AST] = []
    current: ast.AST = node
    while current in parents:
        current = parents[current]
        ancestors.append(current)

    for ancestor in ancestors:
        if isinstance(ancestor, (ast.Assign, ast.AnnAssign)):
            names = _assigned_names(ancestor)
            if any(
                name.lower() in {
                    "rule_id",
                    "witness_rule_id",
                    "reason_code",
                    "source_family",
                }
                or name.lower().endswith(("_rule", "_rule_id"))
                or (name.isupper() and name.lower().endswith("_kind"))
                for name in names
            ):
                return True
        if isinstance(ancestor, ast.keyword):
            if ancestor.arg in {
                "rule_id",
                "witness_rule_id",
                "source_family",
                "provenance_tags",
            }:
                return True
            if ancestor.arg == "kind":
                # ``kind=`` is only a rule carrier on these typed EE
                # adjudication constructors/helpers.  Generic IR/schema
                # ``kind`` metadata is intentionally not a believed spec.
                adjudication_calls = {
                    "CompileAdjudication",
                    "_append_ee_replay_adjudication",
                    "_ee_orchestration_adjudication",
                    "_record_ee_parse_rejection",
                }
                if any(
                    isinstance(item, ast.Call)
                    and isinstance(item.func, ast.Name)
                    and item.func.id in adjudication_calls
                    for item in ancestors
                ):
                    return True
        if isinstance(ancestor, ast.Call):
            # The EE totalization table's positional constructor argument is its
            # typed rejection/no-op rule code, despite having no keyword name.
            function_name = ancestor.func.id if isinstance(ancestor.func, ast.Name) else ""
            if function_name in {"Reject", "NoopIdempotent"}:
                return True
        if isinstance(ancestor, ast.Dict):
            # Rule-bearing metadata keys remain typed even when their value is
            # nested in a tuple. Arbitrary attrs/schema keys do not grant rule
            # ownership merely because the surrounding call uses ``attrs=``.
            for key, value in zip(ancestor.keys, ancestor.values, strict=True):
                key_value = key.value if isinstance(key, ast.Constant) else None
                if (
                    key_value in _RULE_MAPPING_KEYS
                    and any(item is node for item in ast.walk(value))
                ):
                    return True
                if (
                    node is key
                    and isinstance(key_value, str)
                    and _is_rule_literal(key_value)
                    and any(
                        isinstance(item, ast.keyword) and item.arg == "attrs"
                        for item in ancestors
                    )
                ):
                    return True
        if isinstance(ancestor, ast.IfExp):
            # ``rule: "ee_..." if condition else ""`` in pair-planning is a
            # typed lineage rule field; the value may be nested below the dict.
            for item in ancestors:
                if not isinstance(item, ast.Dict):
                    continue
                for key, value in zip(item.keys, item.values, strict=True):
                    if (
                        value is ancestor
                        and isinstance(key, ast.Constant)
                        and key.value == "rule"
                    ):
                        return True
    return False


def _discover_ee_rule_ids() -> set[str]:
    """Discover static EE rule ids at typed rule/effect carrier seams via AST."""
    found: set[str] = set()
    for path in sorted(_ESTONIA_DIR.glob("*.py")):
        # The catalog is the comparison target, not an emit site.  In particular,
        # its dictionary keys must not make the dead-entry check self-fulfilling.
        if path.name == "spec_ledger_catalog.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        parents = {
            child: parent
            for parent in ast.walk(tree)
            for child in ast.iter_child_nodes(parent)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and _is_rule_literal(node.value)
                and _is_rule_owned_literal(node, parents)
            ):
                found.add(node.value)
    return found


def _discover_ee_rule_ids_from_source(source: str) -> set[str]:
    """Run the ownership recognizer against one synthetic source snippet."""

    tree = ast.parse(dedent(source))
    parents = {
        child: parent
        for parent in ast.walk(tree)
        for child in ast.iter_child_nodes(parent)
    }
    return {
        node.value
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and _is_rule_literal(node.value)
            and _is_rule_owned_literal(node, parents)
        )
    }


def test_estonia_dir_present() -> None:
    # Guard against the discovery silently finding nothing (wrong path / empty glob),
    # which would make the coverage assertion vacuously pass.
    assert _ESTONIA_DIR.is_dir(), _ESTONIA_DIR
    assert list(_ESTONIA_DIR.glob("*.py")), "no estonia modules discovered"


def test_discovery_uses_typed_rule_slots_not_ee_prefixes() -> None:
    """A rule field is positive; nearby metadata and hash domains are negative."""

    discovered = _discover_ee_rule_ids_from_source(
        """
        EE_RULE = "ee_synthetic_constant_rule"
        rule_id = "ee_synthetic_rule_id"
        witness_rule_id = "ee_synthetic_witness"
        source_family = "ee_synthetic_source_family"
        emit(provenance_tags=("ee_synthetic_provenance",))
        _record_ee_parse_rejection(kind="ee_synthetic_adjudication_kind")
        schema = "ee_synthetic_schema"
        schema_kind = "ee_synthetic_schema_kind"
        owner = "ee_synthetic_owner"
        digest = leaf_hash("ee_synthetic_hash_domain", payload)
        metadata = {"kind": "ee_synthetic_kind_metadata"}
        node = IRNode(
            attrs={
                "owner": "ee_synthetic_attrs_owner",
                "ee_synthetic_rule_attr": True,
            }
        )
        pair_id = f"ee_pair:{base_id}:{oracle_id}"
        """
    )

    assert {
        "ee_synthetic_constant_rule",
        "ee_synthetic_rule_id",
        "ee_synthetic_witness",
        "ee_synthetic_source_family",
        "ee_synthetic_provenance",
        "ee_synthetic_adjudication_kind",
        "ee_synthetic_rule_attr",
    } <= discovered
    assert not {
        "ee_synthetic_schema",
        "ee_synthetic_schema_kind",
        "ee_synthetic_owner",
        "ee_synthetic_hash_domain",
        "ee_synthetic_kind_metadata",
        "ee_synthetic_attrs_owner",
        "ee_pair:",
    } & discovered


def test_every_discovered_rule_id_is_cataloged() -> None:
    """Coverage / anti-drift: no EE rule id may lack a believed_spec hypothesis."""
    discovered = _discover_ee_rule_ids()
    assert discovered, "AST discovery found no EE rule-id literals"
    uncataloged = sorted(discovered - set(_EE_RULE_SPECS))
    locations = locate_rule_ids(_ESTONIA_DIR, uncataloged, repo_root=_SRC_ROOT)
    assert not uncataloged, (
        f"{len(uncataloged)} EE witness rule id(s) have no believed_spec entry in "
        "_EE_RULE_SPECS (cataloged fraction < 100%) (id <- emit site):\n"
        f"{format_uncataloged(uncataloged, locations)}"
    )


def test_no_dead_catalog_entries() -> None:
    """Every catalog key must map to a real rule-id literal in src/lawvm/estonia/."""
    discovered = _discover_ee_rule_ids()
    dead = sorted(set(_EE_RULE_SPECS) - discovered)
    assert not dead, (
        f"{len(dead)} _EE_RULE_SPECS key(s) do not correspond to any EE rule-id literal "
        f"(stale/dead entries): {dead}"
    )


def test_all_hypotheses_non_empty() -> None:
    """A cataloged rule must carry a real one-line hypothesis, not a placeholder."""
    empty = sorted(k for k, v in _EE_RULE_SPECS.items() if not v or not v.strip())
    assert not empty, f"empty believed_spec hypotheses: {empty}"


def test_excluded_non_rule_literals_are_not_cataloged() -> None:
    # The documented non-rule literals must not sneak into the catalog as fake rules.
    leaked = sorted(_NON_RULE_LITERALS & set(_EE_RULE_SPECS))
    assert not leaked, f"non-rule literals cataloged as rules: {leaked}"
