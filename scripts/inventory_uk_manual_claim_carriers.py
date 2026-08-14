#!/usr/bin/env python3
"""Inventory UK manual-claim carriers and enforce a review ratchet.

Manual claims are an overlay/evidence plane.  Some claims select an effect or
ordering decision, some emit only a finding, and a small subset builds a typed
effect/operation carrier.  The class fields therefore cannot be treated as a
uniform target API.  This static inventory records that distinction so a new
claim class, claim kind, or load-bearing field cannot silently become replay
authority.

The inventory is deliberately an AST projection rather than a runtime import:
it can audit a partially-installed checkout and does not execute authored
claim code.  The checked-in catalog supplies the reviewed authority boundary;
``--check`` is the CI ratchet and ``--write`` is only for an intentional catalog
refresh followed by review.
"""

from __future__ import annotations

import argparse
import ast
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Iterable


SCHEMA = "lawvm.uk_manual_claim_carrier_inventory.v1"
DEFAULT_CATALOG = Path("notes/UK_MANUAL_CLAIM_CARRIER_INVENTORY.json")
DEFAULT_ROOT = Path("src/lawvm/uk_legislation")

_EXCLUDED_CLASS_SUFFIXES = ("Validation", "Finding", "Result", "Residual")
_AUTHORITY_KINDS = frozenset(
    {
        "effect_selection",
        "ordering_selection",
        "typed_target_insert_or_evidence",
        "evidence_finding_only",
        "effect_builder",
        "proof_only",
    }
)
_TARGET_BOUNDARIES = frozenset(
    {
        "none",
        "validated_text_witness",
        "parsed_at_gate",
        "typed_address_when_replayable",
    }
)

# Reviewed authority boundary for the current primary claim classes.  This is
# intentionally explicit instead of inferred from field names: ``affected_target``
# is a source/evidence witness in several families, while historical claims may
# parse it into a typed address only at their effect-building gate.
_REVIEWED_METADATA: dict[str, tuple[str, str, tuple[str, ...], str]] = {
    "src/lawvm/uk_legislation/application_overlay_claim.py::ApplicationOverlayClaim": (
        "evidence_finding_only",
        "validated_text_witness",
        ("affected_target", "applying_provision_ref", "deictic_applying_provision"),
        "Application overlays retain scope evidence and never mutate base text.",
    ),
    "src/lawvm/uk_legislation/appropriate_place_claim.py::AppropriatePlaceInsertClaim": (
        "typed_target_insert_or_evidence",
        "typed_address_when_replayable",
        (
            "target_address",
            "target_list_eid",
            "preceding_sibling_eid",
            "following_sibling_eid",
            "container_kind",
        ),
        "Generic placement remains evidence-only; local-list/table carriers require a typed address.",
    ),
    "src/lawvm/uk_legislation/contingent_commencement_claim.py::ContingentCommencementClaim": (
        "effect_selection",
        "none",
        (),
        "The claim selects a temporal effect branch and never supplies a tree target.",
    ),
    "src/lawvm/uk_legislation/deixis_application_claim.py::DeixisInApplicationClaim": (
        "evidence_finding_only",
        "validated_text_witness",
        ("affected_target", "deictic_provision_ref", "resolved_provision_eid"),
        "Deixis resolution is a non-replayable finding; the application overlay remains separate.",
    ),
    "src/lawvm/uk_legislation/historical_source_chain_claim.py::HistoricalSourceChainInsertionClaim": (
        "effect_builder",
        "parsed_at_gate",
        ("source_provision", "affected_provisions", "commencement_source_provision"),
        "Historical source bytes and affected references are parsed and witnessed before effect construction.",
    ),
    "src/lawvm/uk_legislation/historical_source_chain_substitution_claim.py::HistoricalSourceChainSubstitutionClaim": (
        "effect_builder",
        "parsed_at_gate",
        ("source_provision", "affected_provisions", "payload_provision"),
        "Historical substitution claims build a source-witnessed effect only after typed target parsing.",
    ),
    "src/lawvm/uk_legislation/historical_table_chain_claim.py::HistoricalTableChainSubstitutionClaim": (
        "effect_builder",
        "parsed_at_gate",
        ("source_provision", "affected_provisions", "commencement_source_provision"),
        "Historical table-chain targets are parsed at the effect gate and retain source/commencement proof.",
    ),
    "src/lawvm/uk_legislation/historical_table_effect_claim.py::HistoricalTableEffectClaim": (
        "effect_builder",
        "parsed_at_gate",
        ("source_provision", "affected_provisions"),
        "Historical table effects carry source table geometry and parse affected provisions before lowering.",
    ),
    "src/lawvm/uk_legislation/historical_text_effect_claim.py::HistoricalTextEffectClaim": (
        "effect_builder",
        "parsed_at_gate",
        ("source_provision", "affected_provisions"),
        "Historical text effects parse one owned affected reference before building the typed effect.",
    ),
    "src/lawvm/uk_legislation/oracle_suspect_claim.py::OracleSuspectClaim": (
        "proof_only",
        "validated_text_witness",
        ("suspect_eids", "affected_target"),
        "Oracle-suspect claims classify comparison evidence and cannot rewrite replay state.",
    ),
    "src/lawvm/uk_legislation/oracle_suspect_claim.py::OracleSuspectProofClaim": (
        "proof_only",
        "none",
        (),
        "The proof claim joins exact subject/account/coordinate/receipt evidence only.",
    ),
    "src/lawvm/uk_legislation/range_to_container_claim.py::RangeToContainerClaim": (
        "evidence_finding_only",
        "validated_text_witness",
        ("container_eid", "resolved_member_eids"),
        "Range expansion remains a non-replayable ordered-member finding.",
    ),
    "src/lawvm/uk_legislation/same_moment_precedence_claim.py::SameMomentPrecedenceClaim": (
        "ordering_selection",
        "validated_text_witness",
        ("affected_target",),
        "Precedence claims select only an exact detected conflict; input order never supplies precedence.",
    ),
    "src/lawvm/uk_legislation/savings_omission_claim.py::SavingsScopedOmissionClaim": (
        "evidence_finding_only",
        "validated_text_witness",
        ("affected_target",),
        "Savings-scoped omission claims preserve applicability evidence and do not mutate base text.",
    ),
    "src/lawvm/uk_legislation/source_feed_reconciliation_claim.py::SourceFeedReconciliationClaim": (
        "evidence_finding_only",
        "validated_text_witness",
        ("source_named_target", "feed_named_target", "resolved_target_eid"),
        "Source/feed reconciliation emits a typed finding; a resolved EID is never replay authority by itself.",
    ),
}


@dataclass(frozen=True, slots=True)
class UKManualClaimCarrierSite:
    """One primary authored claim dataclass discovered in the UK frontend."""

    site_id: str
    path: str
    class_name: str
    fields: tuple[str, ...]
    claim_kinds: tuple[str, ...]
    authority_kind: str
    target_boundary: str
    target_fields: tuple[str, ...]
    review_reason: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _claim_class(node: ast.ClassDef) -> bool:
    return node.name.endswith("Claim") and not node.name.endswith(
        _EXCLUDED_CLASS_SUFFIXES
    )


def _class_fields(node: ast.ClassDef) -> tuple[str, ...]:
    fields: list[str] = []
    for statement in node.body:
        if isinstance(statement, (ast.AnnAssign, ast.Assign)):
            targets = (
                (statement.target,)
                if isinstance(statement, ast.AnnAssign)
                else tuple(statement.targets)
            )
            for target in targets:
                if isinstance(target, ast.Name) and target.id not in fields:
                    fields.append(target.id)
    return tuple(fields)


def _claim_kind_constants(
    tree: ast.Module,
    *,
    repo_root: Path,
    seen_modules: frozenset[Path] = frozenset(),
) -> tuple[str, ...]:
    kinds: list[str] = []
    for statement in tree.body:
        if isinstance(statement, ast.ImportFrom):
            module = statement.module or ""
            if not module.startswith("lawvm."):
                continue
            imported_names = tuple(
                alias.name
                for alias in statement.names
                if "CLAIM_KIND" in alias.name
            )
            if not imported_names:
                continue
            module_path = repo_root / "src" / Path(*module.split("."))
            module_path = module_path.with_suffix(".py")
            if module_path in seen_modules or not module_path.exists():
                continue
            try:
                imported_tree = ast.parse(
                    module_path.read_text(encoding="utf-8"),
                    filename=str(module_path),
                )
            except (OSError, SyntaxError) as exc:
                raise RuntimeError(f"cannot parse imported claim-kind module {module}: {exc}") from exc
            imported = _claim_kind_constants(
                imported_tree,
                repo_root=repo_root,
                seen_modules=seen_modules | {module_path},
            )
            kinds.extend(imported)
            continue
        if not isinstance(statement, (ast.Assign, ast.AnnAssign)):
            continue
        targets = (
            (statement.target,)
            if isinstance(statement, ast.AnnAssign)
            else tuple(statement.targets)
        )
        if not any(
            isinstance(target, ast.Name) and "CLAIM_KIND" in target.id
            for target in targets
        ):
            continue
        value = statement.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            if value.value not in kinds:
                kinds.append(value.value)
        elif isinstance(value, (ast.Set, ast.Tuple, ast.List)):
            for item in value.elts:
                if isinstance(item, ast.Constant) and isinstance(item.value, str):
                    if item.value not in kinds:
                        kinds.append(item.value)
    return tuple(sorted(set(kinds)))


def _module_class_sites(
    path: Path, *, repo_root: Path
) -> tuple[UKManualClaimCarrierSite, ...]:
    relative = path.resolve().relative_to(repo_root.resolve()).as_posix()
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
    except (OSError, SyntaxError) as exc:
        raise RuntimeError(f"cannot parse {relative}: {exc}") from exc
    claim_kinds = _claim_kind_constants(tree, repo_root=repo_root)
    sites: list[UKManualClaimCarrierSite] = []
    for node in tree.body:
        if not isinstance(node, ast.ClassDef) or not _claim_class(node):
            continue
        fields = _class_fields(node)
        site_id = f"{relative}::{node.name}"
        metadata = _REVIEWED_METADATA.get(site_id)
        if metadata is None:
            # A newly found class is intentionally unclassified and fails the
            # ratchet until a human names its authority boundary.
            authority_kind = "unclassified"
            target_boundary = "none"
            target_fields = tuple(
                field
                for field in fields
                if any(
                    token in field.casefold()
                    for token in ("target", "eid", "provision", "container")
                )
            )
            review_reason = "new primary claim carrier requires an explicit authority review"
        else:
            authority_kind, target_boundary, target_fields, review_reason = metadata
        sites.append(
            UKManualClaimCarrierSite(
                site_id=site_id,
                path=relative,
                class_name=node.name,
                fields=fields,
                claim_kinds=claim_kinds,
                authority_kind=authority_kind,
                target_boundary=target_boundary,
                target_fields=target_fields,
                review_reason=review_reason,
            )
        )
    return tuple(sites)


def inventory_paths(
    roots: Iterable[Path], *, repo_root: Path
) -> tuple[UKManualClaimCarrierSite, ...]:
    sites: list[UKManualClaimCarrierSite] = []
    for root in roots:
        if not root.exists():
            continue
        for path in sorted(root.glob("*_claim.py")):
            sites.extend(_module_class_sites(path, repo_root=repo_root))
    return tuple(sorted(sites, key=lambda site: site.site_id))


def inventory_violations(
    current: Iterable[UKManualClaimCarrierSite],
    baseline: Iterable[UKManualClaimCarrierSite],
) -> tuple[str, ...]:
    current_rows = tuple(current)
    baseline_rows = tuple(baseline)
    baseline_by_id = {site.site_id: site for site in baseline_rows}
    current_by_id = {site.site_id: site for site in current_rows}
    violations: list[str] = []
    for previous in baseline_rows:
        if previous.site_id not in current_by_id:
            violations.append(f"claim carrier disappeared and requires review: {previous.site_id}")
    for site in current_rows:
        previous = baseline_by_id.get(site.site_id)
        if previous is None:
            violations.append(f"new claim carrier requires review: {site.site_id}")
            continue
        if previous.fields != site.fields:
            violations.append(
                f"claim carrier fields changed for {site.site_id}: "
                f"{previous.fields!r} -> {site.fields!r}"
            )
        if previous.claim_kinds != site.claim_kinds:
            violations.append(
                f"claim kind constants changed for {site.site_id}: "
                f"{previous.claim_kinds!r} -> {site.claim_kinds!r}"
            )
        if site.authority_kind not in _AUTHORITY_KINDS:
            violations.append(f"claim carrier authority is unclassified: {site.site_id}")
        if site.target_boundary not in _TARGET_BOUNDARIES:
            violations.append(f"claim carrier target boundary is unclassified: {site.site_id}")
        if previous.authority_kind != site.authority_kind:
            violations.append(
                f"claim carrier authority changed for {site.site_id}: "
                f"{previous.authority_kind!r} -> {site.authority_kind!r}"
            )
        if previous.target_boundary != site.target_boundary:
            violations.append(
                f"claim carrier target boundary changed for {site.site_id}: "
                f"{previous.target_boundary!r} -> {site.target_boundary!r}"
            )
        if previous.target_fields != site.target_fields:
            violations.append(
                f"claim carrier target fields changed for {site.site_id}: "
                f"{previous.target_fields!r} -> {site.target_fields!r}"
            )
        if previous.review_reason != site.review_reason:
            violations.append(
                f"claim carrier review reason changed for {site.site_id}"
            )
        missing_target_fields = set(site.target_fields) - set(site.fields)
        if missing_target_fields:
            violations.append(
                f"claim carrier target fields disappeared for {site.site_id}: "
                f"{sorted(missing_target_fields)!r}"
            )
    return tuple(violations)


def _catalog_string_field(row: dict[str, object], index: int, name: str) -> str:
    value = row.get(name)
    if not isinstance(value, str):
        raise ValueError(
            f"manual claim carrier row {index} field {name!r} must be a string"
        )
    return value


def _catalog_string_tuple_field(
    row: dict[str, object], index: int, name: str
) -> tuple[str, ...]:
    value = row.get(name)
    if not isinstance(value, list):
        raise ValueError(
            f"manual claim carrier row {index} field {name!r} must be a string list"
        )
    strings = tuple(item for item in value if isinstance(item, str))
    if len(strings) != len(value):
        raise ValueError(
            f"manual claim carrier row {index} field {name!r} must be a string list"
        )
    return strings


def _read_catalog(path: Path) -> tuple[UKManualClaimCarrierSite, ...]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(
            f"manual claim carrier catalog schema {data.get('schema')!r} does not match {SCHEMA!r}"
        )
    rows = data.get("carriers")
    if not isinstance(rows, list):
        raise ValueError("manual claim carrier catalog must contain a carriers list")
    carriers: list[UKManualClaimCarrierSite] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"manual claim carrier row {index} must be an object")
        if not all(isinstance(key, str) for key in row):
            raise ValueError(f"manual claim carrier row {index} keys must be strings")
        typed_row: dict[str, object] = {
            key: value for key, value in row.items() if isinstance(key, str)
        }

        carriers.append(
            UKManualClaimCarrierSite(
                site_id=_catalog_string_field(typed_row, index, "site_id"),
                path=_catalog_string_field(typed_row, index, "path"),
                class_name=_catalog_string_field(typed_row, index, "class_name"),
                fields=_catalog_string_tuple_field(typed_row, index, "fields"),
                claim_kinds=_catalog_string_tuple_field(
                    typed_row, index, "claim_kinds"
                ),
                authority_kind=_catalog_string_field(
                    typed_row, index, "authority_kind"
                ),
                target_boundary=_catalog_string_field(
                    typed_row, index, "target_boundary"
                ),
                target_fields=_catalog_string_tuple_field(
                    typed_row, index, "target_fields"
                ),
                review_reason=_catalog_string_field(
                    typed_row, index, "review_reason"
                ),
            )
        )
    return tuple(carriers)


def _write_catalog(path: Path, sites: tuple[UKManualClaimCarrierSite, ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": SCHEMA,
        "carrier_count": len(sites),
        "carriers": [site.to_dict() for site in sites],
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    sites = inventory_paths((args.repo_root / DEFAULT_ROOT,), repo_root=args.repo_root)
    if args.write:
        _write_catalog(args.catalog, sites)
    if args.check:
        baseline = _read_catalog(args.catalog)
        violations = inventory_violations(sites, baseline)
        if violations:
            for violation in violations:
                print(f"ERROR: {violation}")
            return 1
        print(f"UK manual-claim carrier inventory clean: {len(sites)} carriers")
    elif not args.write:
        print(json.dumps({"schema": SCHEMA, "carriers": [site.to_dict() for site in sites]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
